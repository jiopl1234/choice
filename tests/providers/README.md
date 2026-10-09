# Provider verification record

2026-10-09. Tests exercise the public choose/complete calls through the official
TypeSafe SDK's httpx2.MockTransport or the LLM adapter's httpx.MockTransport.
The autouse socket/DNS guard prevents accidental external network requests.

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

Completion schemas use JSON Schema 2020-12 with an object root, required object
properties, additionalProperties=false and local JSON pointer refs. No remote
schema resolution is allowed. Requests snapshot their supplied state/schema;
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
