# Provider verification record

2026-10-09. Tests exercise the public choose/complete calls through the official
TypeSafe SDK's httpx2.MockTransport or the LLM adapter's httpx.MockTransport.
The shared tests/conftest.py autouse guard prevents accidental external requests
at socket/DNS and urllib/httpx/httpx2 URL boundaries, including through a local
proxy. It defaults CHOICE_AI_MODE to unconfigured for every test.

The implementation used red/green slices for the wire request, unknown choices,
safe HTTP failures/retry ownership, strict output validation, missing/partial
configuration, inflight concurrency and the total request deadline. A failed
assertion or missing export was observed before implementing each slice.

Integration defect: the first partial-live-configuration red test, before the
network guard was added, used the default Jev API URL with a fabricated test key.
One real authentication request returned HTTP 401. No successful generation was
observed; billing was not independently verified. The factory now creates both
live providers only when both configurations are complete, the regression test
injects MockTransport, and all tests prohibit external socket/DNS use (loopback is
allowed for the Windows asyncio loop's internal socket pair). This event must
not be described as a completely offline test run.

Chinese model quality, real quotas, latency, costs and paid model generation
remain unverified. Credentials/endpoints are to be configured by the user later.

## Public integration

Import AIConfig and create_providers from choice.ai. Load AIConfig.from_env() and
create_providers(config) once per local service, use providers.decision.choose
and providers.llm.complete, and await providers.aclose() during shutdown. The
factory makes no request. Live mode requires complete Jev and LLM configuration;
an incomplete pair leaves both boundaries unconfigured. Fixture mode is explicit
and gives empty Scripted providers; inject authored scripts for test scenarios.

Jev uses typesafe-sdk 0.7.3 (httpx2 transport), an explicit model ID and
Choice(instructions=question, criteria={option: None}). The question text must
name its target; the internal question key is only a response identifier.
Jev's base URL is the API root (SDK appends /v1/systemone). The LLM's base URL
includes its API prefix, conventionally /v1; the adapter appends chat/completions.
It requires OpenAI-compatible strict json_schema response_format support.

Completion schemas use a JSON Schema 2020-12 subset with an object root, required
object properties, additionalProperties=false and root-local JSON pointer refs.
Only actual schema nodes are valid reference targets; annotations, enum/const
values and ordinary strings cannot become schemas through a ref. Scope/dialect
changes and dynamic references ($id, $dynamicRef, anchors, nested $schema and
other unsupported keywords) are rejected before the provider request. Live and
fixture validation share an explicit empty referencing.Registry whose default
retriever refuses resources outside the in-memory root. Resolution failures are
reported as safe structured failures. No remote schema resolution is allowed.
Requests snapshot their supplied state/schema;
there is no conversation history shared between calls. The session remains
responsible for NPC knowledge views and for checking event epochs before commit.

ModelResult.payload is a string choice or a validated JSON object; failure is a
safe structured ModelFailure, and usage reports actual provider token counts
(None when unknown) plus the number of attempted HTTP requests. Authentication
and request/output validation are terminal; rate/overload/connection/timeout
errors have one finite retry owner. SDK retries are disabled. The configured
timeout covers queue, requests and retry waits; caller cancellation propagates.

Current defaults are 30 seconds, 4 inflight calls per provider, at most 3 attempts,
256,000 UTF-8 bytes of input and 2,000,000 bytes for parsed LLM responses. These
are implementation limits, not measured capacity promises. Role fairness and
request/token throughput control remain part of the later scheduling ticket.

## Final verification for this segment

- `.venv/Scripts/python.exe -m pytest tests/providers -q`: 48 passed.
- `.venv/Scripts/python.exe -m mypy backend/choice/ai`: no issues in 9 source files.
- `.venv/Scripts/python.exe -m ruff check backend/choice/ai tests/providers`: passed.
- `.venv/Scripts/python.exe -m ruff format --check backend/choice/ai tests/providers`:
  15 files already formatted.

Codebase-memory search/trace/snippet used the indexed project
C-Users-Chinese-choice. Coverage checks reported metadata_changed after edits;
the current source was therefore read directly instead of treating graph output
as a freshness guarantee. No .codegraph directory was present in this segment.

## Standards review correction

The first implementation checked only $ref and traversed arbitrary dictionaries.
Four new public complete+MockTransport tests first failed for a remote $dynamicRef,
a nested $id changing the local-ref scope, a pointer to plain text and a pointer
to an annotation dictionary. All four now reject the schema before any model
request or urllib retrieval. Positive cases preserve $defs, nested root references,
JSON pointer escaping, annotation data and reserved words used as property names.
Scripted completions share the same restrictions and validation registry.

The test network guard moved from tests/providers/conftest.py to tests/conftest.py;
loopback and localhost remain available for Windows asyncio and local service
tests. Default test mode is unconfigured, even when the user's process environment
contains live settings. Explicit mapping configuration/MockTransport tests remain
available; real model evaluation must run separately from pytest.

Review correction verification: all 64 provider tests passed; the focused
schema/config/network guard files passed 22 tests after final formatting.
tests/runtime/test_session.py passed 16 tests and
tests/launcher/test_live_service.py passed 2 local-service tests with the shared
fixture. mypy passed 9 AI source files; ruff check and format-check passed the
17 scoped Python files. The full project suite was deliberately left for the
end of implementation as required by the parent workflow.
