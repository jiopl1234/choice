"""Validate JSON without accepting non-finite numbers or duplicate keys."""

import json
import re
from collections.abc import Mapping
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.exceptions import Unresolvable

_SCHEMA_MAPS = {"$defs", "properties"}
_SCHEMA_LISTS = {"allOf", "anyOf", "oneOf", "prefixItems"}
_SCHEMA_SINGLE = {"items", "not", "additionalProperties"}
_SCHEMA_KEYWORDS = (
    _SCHEMA_MAPS
    | _SCHEMA_LISTS
    | _SCHEMA_SINGLE
    | {
        "$schema",
        "$ref",
        "type",
        "required",
        "title",
        "description",
        "default",
        "examples",
        "deprecated",
        "readOnly",
        "writeOnly",
        "enum",
        "const",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
    }
)
_DIALECT = "https://json-schema.org/draft/2020-12/schema"
# Explicit container nesting bound. CPython's C decoder otherwise stops at its
# per-platform C recursion limit (3.12: about 10000 on Linux, 3000 on Windows),
# so the same response would decode on one machine and not on another. This
# is far below every such limit and above the 64 levels snapshot_json accepts.
JSON_MAX_DEPTH = 128


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number.")


def check_json_depth(value: Any, limit: int = JSON_MAX_DEPTH) -> None:
    """Reject decoded JSON whose container nesting exceeds `limit`, iteratively."""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if not isinstance(item, dict | list):
            continue
        if depth > limit:
            raise ValueError("JSON nesting is too deep.")
        children = item.values() if isinstance(item, dict) else item
        stack.extend((child, depth + 1) for child in children)


def decode_json(content: str | bytes) -> Any:
    try:
        value = json.loads(
            content, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
    except RecursionError:
        raise ValueError("JSON nesting is too deep.") from None
    check_json_depth(value)
    return value


class ContextLimitError(ValueError):
    """The complete input cannot be sent within the configured context limit."""


def snapshot_json(value: Any, *, secret: str = "", max_bytes: int = 256_000) -> Any:
    def check(item: Any, depth: int = 0) -> None:
        if depth > 64:
            raise ValueError("JSON nesting is too deep.")
        if isinstance(item, str):
            if secret and secret in item:
                raise ValueError("Credentials cannot be model content.")
        elif isinstance(item, Mapping):
            for key, entry in item.items():
                if not isinstance(key, str):
                    raise ValueError("JSON object keys must be strings.")
                check(key, depth + 1)
                check(entry, depth + 1)
        elif isinstance(item, (list, tuple)):
            for entry in item:
                check(entry, depth + 1)

    check(value)
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode("utf-8")) > max_bytes:
        raise ContextLimitError("Model content exceeds the request size limit.")
    return decode_json(encoded)


def check_schema(schema: Mapping[str, Any]) -> None:
    Draft202012Validator.check_schema(schema)
    if schema.get("type") != "object":
        raise ValueError("The response schema must have an object root.")

    schema_paths: set[tuple[str, ...]] = set()
    references: list[str] = []

    def visit(node: Any, path: tuple[str, ...]) -> None:
        if not isinstance(node, (dict, bool)):
            raise ValueError("A schema node must be an object or boolean.")
        schema_paths.add(path)
        if isinstance(node, bool):
            return
        if set(node) - _SCHEMA_KEYWORDS:
            raise ValueError("Unsupported response schema keyword.")
        if "$schema" in node and (path or node["$schema"] != _DIALECT):
            raise ValueError("Only a root JSON Schema 2020-12 dialect is supported.")
        if "$ref" in node:
            references.append(node["$ref"])
        node_type = node.get("type")
        if node_type == "object" or isinstance(node_type, list) and "object" in node_type:
            if node.get("additionalProperties") is not False:
                raise ValueError("Strict objects must forbid additional properties.")
            if set(node.get("required", [])) != set(node.get("properties", {})):
                raise ValueError("Strict object properties must all be required.")
        # Only schema-bearing keywords are traversed; annotations and literal values are data.
        for keyword in _SCHEMA_MAPS & node.keys():
            for name, child in node[keyword].items():
                visit(child, (*path, keyword, name))
        for keyword in _SCHEMA_LISTS & node.keys():
            for index, child in enumerate(node[keyword]):
                visit(child, (*path, keyword, str(index)))
        for keyword in _SCHEMA_SINGLE & node.keys():
            visit(node[keyword], (*path, keyword))

    visit(dict(schema), ())
    for reference in references:
        if (reference != "#" and not reference.startswith("#/")) or "%" in reference:
            raise ValueError("Only root-local JSON pointer schema references are supported.")
        parts = [] if reference == "#" else reference[2:].split("/")
        if any(re.search(r"~(?![01])", part) for part in parts):
            raise ValueError("Invalid JSON pointer escape.")
        target = tuple(part.replace("~1", "/").replace("~0", "~") for part in parts)
        if target not in schema_paths:
            raise ValueError("A reference must identify a schema node in the root document.")


def validate_output(schema: Mapping[str, Any], payload: Any) -> None:
    """Resolve from the in-memory root only; retrieval never reads files or makes requests."""
    try:
        # An explicit empty Registry uses referencing's refusing default retriever,
        # rather than jsonschema's omitted-registry HTTP retrieval compatibility path.
        Draft202012Validator(schema, registry=Registry()).validate(payload)
    except Unresolvable:
        raise ValueError("The response schema reference could not be resolved locally.") from None
