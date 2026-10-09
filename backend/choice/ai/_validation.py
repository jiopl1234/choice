"""Validate JSON without accepting non-finite numbers or duplicate keys."""

import json
from collections.abc import Mapping
from typing import Any

from jsonschema import Draft202012Validator


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number.")


def decode_json(content: str | bytes) -> Any:
    return json.loads(content, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)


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
        raise ValueError("Model content exceeds the request size limit.")
    return decode_json(encoded)


def check_schema(schema: Mapping[str, Any]) -> None:
    Draft202012Validator.check_schema(schema)
    if schema.get("type") != "object":
        raise ValueError("The response schema must have an object root.")

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            reference = node.get("$ref")
            if isinstance(reference, str):
                if reference != "#" and not reference.startswith("#/"):
                    raise ValueError("Only local JSON pointer schema references are supported.")
                target: Any = schema
                if reference != "#":
                    for part in reference[2:].split("/"):
                        target = target[part.replace("~1", "/").replace("~0", "~")]
            if node.get("type") == "object":
                properties = node.get("properties", {})
                if node.get("additionalProperties") is not False:
                    raise ValueError("Strict objects must forbid additional properties.")
                if set(node.get("required", [])) != set(properties):
                    raise ValueError("Strict object properties must all be required.")
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(dict(schema))
