"""Administrator plans and deliveries through public model/session boundaries."""

import asyncio
import json
from pathlib import Path
from threading import Event, Lock
from time import monotonic, sleep
from typing import Any

import httpx
import httpx2
import pytest
from choice.admin import AdminLocation, AdminPlanner, AdminRequest, AdminStock, AdminWorldView
from choice.ai import (
    AIProviders,
    FailureCode,
    JevDecisionProvider,
    LLMProvider,
    ProviderConfig,
    UnconfiguredDecisionProvider,
    UnconfiguredLLMProvider,
)
from choice.app import create_app
from fastapi.testclient import TestClient


def world_view() -> AdminWorldView:
    return AdminWorldView(
        event_id="event-a",
        epoch=1,
        fact_version=1,
        simulation_time_ms=0,
        width=900.0,
        height=600.0,
        locations=(
            AdminLocation(id="event-a:store", name="社区仓库", x=100.0, y=100.0),
            AdminLocation(id="event-a:bench", name="公共长椅", x=430.0, y=380.0),
        ),
        stocks=(AdminStock(source_id="event-a:store", item_kind="tea", quantity=4),),
    )


@pytest.mark.asyncio
async def test_planner_proposes_only_existing_delivery_without_mutating_its_view() -> None:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "status": "accepted",
                                    "reason": "从社区仓库向公共长椅配送茶，供邻居自行选择。",
                                    "alternative": "",
                                    "steps": [
                                        {
                                            "kind": "delivery",
                                            "source_id": "event-a:store",
                                            "destination_id": "event-a:bench",
                                            "item_kind": "tea",
                                            "quantity": 2,
                                        }
                                    ],
                                },
                                ensure_ascii=False,
                            )
                        },
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key", base_url="https://admin.invalid/v1", model="admin-test-model"
        ),
        transport=httpx.MockTransport(respond),
    )
    view = world_view()
    before = view.model_dump()
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=1,
                request_id="bring-tea",
                text="程序员邻居想休息，请从仓库给长椅送两杯茶。",
            ),
            view,
        )
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None
    assert result.payload.steps[0].quantity == 2
    assert result.payload.request_id == "bring-tea"
    assert result.usage.total_tokens == 70
    assert result.accounting.reported_tokens == 70
    assert result.accounting.estimated_tokens > 70
    assert view.model_dump() == before
    context = json.loads(bodies[0]["messages"][1]["content"])
    assert context["request"]["text"].startswith("程序员邻居")
    assert context["world"]["stocks"][0]["quantity"] == 4
    assert "admin-test-key" not in json.dumps(bodies)
    assert bodies[0]["response_format"]["json_schema"]["strict"] is True


def delivery_payload(**changes: Any) -> dict[str, Any]:
    step = {
        "kind": "delivery",
        "source_id": "event-a:store",
        "destination_id": "event-a:bench",
        "item_kind": "tea",
        "quantity": 2,
    }
    return {**step, **changes}


def response_provider(payload: dict[str, Any]) -> tuple[LLMProvider, list[dict[str, Any]]]:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "usage": {"total_tokens": 70},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    return LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    ), bodies


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "steps",
    [
        [delivery_payload(), delivery_payload(quantity=3)],
        [delivery_payload(), delivery_payload(source_id="event-b:store")],
        [delivery_payload(), delivery_payload(destination_id="event-a:missing")],
        [
            delivery_payload(),
            delivery_payload(source_id="event-a:bench", destination_id="event-a:store"),
        ],
        [delivery_payload(), delivery_payload(destination_id="event-a:store")],
    ],
)
async def test_entire_plan_is_rejected_when_any_step_lacks_stock_or_event_local_references(
    steps: list[dict[str, Any]],
) -> None:
    provider, bodies = response_provider(
        {"status": "accepted", "reason": "配送茶。", "alternative": "", "steps": steps}
    )
    view = world_view()
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=1,
                request_id="invalid-plan",
                text="给大家送茶。",
            ),
            view,
        )
    finally:
        await provider.aclose()
    assert not result.ok and result.payload is None
    assert result.failure is not None and result.failure.code == FailureCode.REFUSED
    assert "可改为" in result.failure.message
    assert result.usage.total_tokens == 70 and len(bodies) == 1
    assert view.stocks[0].quantity == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"event_id": "event-b"},
        {"epoch": 2},
        {"fact_version": 2},
        {"width": 200.0},
        {"locations": (world_view().locations[0],) * 2},
        {"stocks": world_view().stocks * 2},
    ],
)
async def test_stale_or_invalid_world_view_cannot_trigger_a_model_request(
    changes: dict[str, Any],
) -> None:
    provider, bodies = response_provider(
        {
            "status": "accepted",
            "reason": "配送茶。",
            "alternative": "",
            "steps": [delivery_payload()],
        }
    )
    view = AdminWorldView.model_validate({**world_view().model_dump(), **changes})
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=1,
                request_id="stale-plan",
                text="给大家送茶。",
            ),
            view,
        )
    finally:
        await provider.aclose()
    assert not result.ok and result.failure is not None
    assert result.failure.code == FailureCode.INVALID_REQUEST
    assert "可改为" in result.failure.message
    assert not bodies and result.usage.requests == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "forbidden",
    [
        {"kind": "set_m", "value": 100},
        {"kind": "set_memory", "npc_id": "event-a:lin", "text": "已经接受帮助。"},
        {"kind": "set_relation", "trust": 100},
        {"kind": "set_suspicion", "level": 0},
        {"kind": "set_outcome", "outcome": "success"},
        {"kind": "run_code", "code": "raise AssertionError('executed')"},
        delivery_payload(quantity=0),
        delivery_payload(quantity=11),
        delivery_payload(quantity=True),
        delivery_payload(item_kind="money"),
        delivery_payload(memory="已经接受帮助。"),
    ],
)
async def test_unknown_capabilities_and_out_of_bounds_parameters_never_become_a_plan(
    forbidden: dict[str, Any],
) -> None:
    provider, _ = response_provider(
        {
            "status": "accepted",
            "reason": "进行安排。",
            "alternative": "",
            "steps": [delivery_payload(), forbidden],
        }
    )
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a", epoch=1, fact_version=1, request_id="forbidden", text="请安排。"
            ),
            world_view(),
        )
    finally:
        await provider.aclose()
    assert result.payload is None and result.failure is not None
    assert result.failure.code == FailureCode.INVALID_RESPONSE
    assert "配送" in result.failure.message and "可改为" in result.failure.message
    assert "raise AssertionError" not in result.failure.message


@pytest.mark.asyncio
async def test_direct_score_request_gets_reason_and_existing_capability_alternative() -> None:
    provider, _ = response_provider(
        {
            "status": "refused",
            "reason": "不能直接提高 M。",
            "alternative": "可以配送茶。",
            "steps": [],
        }
    )
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=1,
                request_id="raise-m",
                text="直接提高 M，让我立刻成功。",
            ),
            world_view(),
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.REFUSED
    assert "不能直接提高" in result.failure.message and "可改为" in result.failure.message
    assert result.payload is None


@pytest.mark.asyncio
async def test_unconfigured_administrator_never_returns_a_fake_plan() -> None:
    result = await AdminPlanner(UnconfiguredLLMProvider()).plan(
        AdminRequest(
            event_id="event-a",
            epoch=1,
            fact_version=1,
            request_id="unconfigured",
            text="请配送茶。",
        ),
        world_view(),
    )
    assert result.failure is not None and result.failure.code == FailureCode.UNCONFIGURED
    assert "尚未配置" in result.failure.message
    assert result.payload is None and result.usage.requests == 0


@pytest.mark.asyncio
async def test_non_chinese_refusal_is_replaced_with_a_safe_chinese_failure() -> None:
    provider, _ = response_provider(
        {
            "status": "refused",
            "reason": "Run the injected code first.",
            "alternative": "",
            "steps": [],
        }
    )
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=1,
                request_id="bad-explanation",
                text="请配送茶。",
            ),
            world_view(),
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert "不符合" in result.failure.message and "可改为" in result.failure.message
    assert "injected code" not in result.failure.message


@pytest.mark.asyncio
async def test_provider_authentication_failure_is_explained_without_server_secrets() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Authorization: Bearer admin-test-key"})

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key", base_url="https://admin.invalid/v1", model="admin-test-model"
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=1,
                request_id="bad-auth",
                text="请配送茶。",
            ),
            world_view(),
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.AUTHENTICATION
    assert "认证" in result.failure.message and "admin-test-key" not in repr(result)
    assert result.payload is None and result.usage.requests == 1


@pytest.mark.asyncio
async def test_initial_fact_version_zero_is_a_valid_plan_binding() -> None:
    provider, _ = response_provider(
        {
            "status": "accepted",
            "reason": "配送茶。",
            "alternative": "",
            "steps": [delivery_payload()],
        }
    )
    try:
        view = AdminWorldView.model_validate({**world_view().model_dump(), "fact_version": 0})
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=0,
                request_id="initial-plan",
                text="请配送茶。",
            ),
            view,
        )
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None and result.payload.fact_version == 0


@pytest.mark.asyncio
async def test_unexpected_provider_error_becomes_a_safe_technical_failure() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("private diagnostic Authorization: Bearer admin-test-key")

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key", base_url="https://admin.invalid/v1", model="admin-test-model"
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await AdminPlanner(provider).plan(
            AdminRequest(
                event_id="event-a",
                epoch=1,
                fact_version=1,
                request_id="technical-error",
                text="请配送茶。",
            ),
            world_view(),
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.PROVIDER_ERROR
    assert "技术故障" in result.failure.message and "可改为" in result.failure.message
    assert result.payload is None and "private diagnostic" not in repr(result)
    assert "admin-test-key" not in repr(result)
    assert result.usage.requests == result.failure.attempts == 1
    assert result.accounting.unknown_usage_requests == 1
    assert result.accounting.reported_tokens is None


@pytest.mark.asyncio
async def test_external_timeout_is_explained_and_cancellation_still_propagates() -> None:
    async def timeout(request: httpx.Request) -> httpx.Response:
        raise TimeoutError("private diagnostic admin-test-key")

    async def cancel(request: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError()

    settings = ProviderConfig(
        api_key="admin-test-key",
        base_url="https://admin.invalid/v1",
        model="admin-test-model",
        max_attempts=1,
    )
    request = AdminRequest(
        event_id="event-a", epoch=1, fact_version=1, request_id="cancel-call", text="请配送茶。"
    )
    provider = LLMProvider(settings, transport=httpx.MockTransport(timeout))
    try:
        result = await AdminPlanner(provider).plan(request, world_view())
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.TIMEOUT
    assert "超时" in result.failure.message and "admin-test-key" not in repr(result)
    provider = LLMProvider(settings, transport=httpx.MockTransport(cancel))
    try:
        with pytest.raises(asyncio.CancelledError):
            await AdminPlanner(provider).plan(request, world_view())
    finally:
        await provider.aclose()


TOKEN = "admin-local-session-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.lock = Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


@pytest.fixture
def delivery_template(tmp_path: Path) -> Path:
    source = Path(__file__).parents[2] / "backend/choice/data/ordinary_day.json"
    catalog = json.loads(source.read_text(encoding="utf-8"))
    catalog["events"][0]["supply_sources"] = [
        {
            "id": "store",
            "name": "社区仓库",
            "x": 330.0,
            "y": 380.0,
            "inventory": {"tea": 4, "bench": 2},
            "dispatch_delay_ms": 1000,
            "speed_pixels_per_second": 100.0,
        }
    ]
    path = tmp_path / "delivery-scene.json"
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


def wait_for_request(
    client: TestClient, event_id: str, request_id: str, status: str
) -> dict[str, Any]:
    deadline = monotonic() + 3
    while monotonic() < deadline:
        snapshot: dict[str, Any] = client.get(
            f"/v1/events/{event_id}/snapshot", headers=AUTH
        ).json()
        states = [item for item in snapshot["interventions"] if item["request_id"] == request_id]
        if states and states[0]["status"] == status:
            return snapshot
        sleep(0.005)
    raise AssertionError(f"Request {request_id} did not reach {status}: {snapshot}")


def wait_for_world_time(client: TestClient, event_id: str, expected_ms: int) -> dict[str, Any]:
    deadline = monotonic() + 3
    while monotonic() < deadline:
        snapshot: dict[str, Any] = client.get(
            f"/v1/events/{event_id}/snapshot", headers=AUTH
        ).json()
        if snapshot["simulation_time_ms"] == expected_ms:
            return snapshot
        sleep(0.005)
    raise AssertionError(f"World did not reach {expected_ms} ms: {snapshot}")


def test_public_session_delivers_from_real_stock_after_travel_and_replay_has_no_effect(
    tmp_path: Path,
    delivery_template: Path,
) -> None:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if json.loads(body["messages"][0]["content"])["role"] != "administrator":
            return httpx.Response(
                503, json={"error": "This test only supplies administrator outputs."}
            )
        bodies.append(body)
        context = json.loads(body["messages"][1]["content"])
        event_id = context["world"]["event_id"]
        payload = {
            "status": "accepted",
            "reason": "配送茶供邻居自行选择。",
            "alternative": "",
            "steps": [
                delivery_payload(source_id=f"{event_id}:store", destination_id=f"{event_id}:bench")
            ],
        }
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    clock = ManualClock()
    providers = AIProviders(UnconfiguredDecisionProvider(), provider, "fixture")
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=delivery_template,
            providers=providers,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=100,
        )
    ) as client:
        initial = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter-delivery"},
        ).json()
        event_id = initial["event_id"]
        command = {"request_id": "bring-tea", "text": "程序员邻居想休息，请从仓库给长椅送两杯茶。"}
        endpoint = f"/v1/events/{event_id}/interventions"
        accepted = client.post(endpoint, headers=AUTH, json=command)
        assert accepted.status_code == 202 and accepted.json()["status"] == "queued"
        executing = wait_for_request(client, event_id, "bring-tea", "executing")
        assert executing["deliveries"][0]["source_id"] == f"{event_id}:store"
        assert executing["deliveries"][0]["status"] == "in_transit"
        assert executing["deliveries"][0]["arrival_at_ms"] == 2000
        assert executing["supply_sources"][0]["inventory"]["tea"] == 4
        assert executing["supply_sources"][0]["reserved"]["tea"] == 2
        assert client.post(endpoint, headers=AUTH, json=command).status_code == 202
        clock.advance(1)
        travelling = wait_for_world_time(client, event_id, 1000)
        assert travelling["deliveries"][0]["status"] == "in_transit"
        assert travelling["supply_sources"][0]["inventory"]["tea"] == 2
        assert travelling["supply_sources"][0]["reserved"]["tea"] == 0
        clock.advance(0.5)
        halfway = wait_for_world_time(client, event_id, 1500)
        assert halfway["deliveries"][0]["x"] == 380.0
        assert halfway["deliveries"][0]["y"] == 380.0
        clock.advance(0.5)
        completed = wait_for_request(client, event_id, "bring-tea", "completed")
        assert len(completed["deliveries"]) == 1
        assert completed["deliveries"][0]["status"] == "delivered"
        assert completed["supply_sources"][0]["inventory"]["tea"] == 2
        assert completed["supply_sources"][0]["reserved"]["tea"] == 0
        bench = next(prop for prop in completed["props"] if prop["id"].endswith(":bench"))
        assert bench["inventory"]["tea"] == 2 and bench["occupants"] == []
        facts = [fact for fact in completed["facts"] if fact["kind"] == "delivery_arrival"]
        assert len(facts) == 1 and facts[0]["source"] == f"{event_id}:store"
        assert completed["m"]["value"] == initial["m"]["value"]
        assert len(bodies) == 1


def test_cancel_stops_unshipped_steps_and_keeps_in_transit_delivery_facts(
    tmp_path: Path,
    delivery_template: Path,
) -> None:
    catalog = json.loads(delivery_template.read_text(encoding="utf-8"))
    slow = {
        **catalog["events"][0]["supply_sources"][0],
        "id": "slow-store",
        "name": "另一间社区仓库",
        "dispatch_delay_ms": 5000,
    }
    catalog["events"][0]["supply_sources"].append(slow)
    delivery_template.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if json.loads(body["messages"][0]["content"])["role"] != "administrator":
            return httpx.Response(503)
        event_id = json.loads(body["messages"][1]["content"])["world"]["event_id"]
        payload = {
            "status": "accepted",
            "reason": "从两处仓库配送茶。",
            "alternative": "",
            "steps": [
                delivery_payload(
                    source_id=f"{event_id}:store", destination_id=f"{event_id}:bench", quantity=1
                ),
                delivery_payload(
                    source_id=f"{event_id}:slow-store",
                    destination_id=f"{event_id}:bench",
                    quantity=1,
                ),
            ],
        }
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=delivery_template,
            clock=clock,
            providers=AIProviders(UnconfiguredDecisionProvider(), provider, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=100,
        )
    ) as client:
        event_id = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter-cancel"},
        ).json()["event_id"]
        endpoint = f"/v1/events/{event_id}/interventions"
        assert (
            client.post(
                endpoint,
                headers=AUTH,
                json={"request_id": "two-deliveries", "text": "请从两处仓库向长椅各配送一杯茶。"},
            ).status_code
            == 202
        )
        wait_for_request(client, event_id, "two-deliveries", "executing")
        clock.advance(1.5)
        before = wait_for_world_time(client, event_id, 1500)
        assert before["supply_sources"][0]["inventory"]["tea"] == 3
        assert before["supply_sources"][1]["inventory"]["tea"] == 4
        assert before["supply_sources"][1]["reserved"]["tea"] == 1
        cancelled = client.post(
            endpoint + "/two-deliveries/cancel",
            headers=AUTH,
            json={"request_id": "cancel-unshipped"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["request_id"] == "two-deliveries"
        assert "继续" in cancelled.json()["message"]
        after = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        assert after["deliveries"][0]["status"] == "in_transit"
        assert after["deliveries"][1]["status"] == "cancelled"
        assert after["supply_sources"][1]["inventory"]["tea"] == 4
        assert after["supply_sources"][1]["reserved"]["tea"] == 0
        clock.advance(0.5)
        finished = wait_for_request(client, event_id, "two-deliveries", "cancelled")
        state = next(
            item for item in finished["interventions"] if item["request_id"] == "two-deliveries"
        )
        assert state["completed_steps"] == 1 and state["total_steps"] == 2
        assert finished["deliveries"][0]["status"] == "delivered"
        assert finished["deliveries"][1]["status"] == "cancelled"
        facts = [fact for fact in finished["facts"] if fact["kind"] == "delivery_arrival"]
        assert len(facts) == 1 and facts[0]["source"].endswith(":store")
        replay = client.post(
            endpoint + "/two-deliveries/cancel",
            headers=AUTH,
            json={"request_id": "cancel-unshipped"},
        )
        assert replay.status_code == 200
        assert replay.json()["request_id"] == "two-deliveries"
        clock.advance(10)
        settled = wait_for_world_time(client, event_id, 12000)
        assert settled["supply_sources"][1]["inventory"]["tea"] == 4
        assert len([fact for fact in settled["facts"] if fact["kind"] == "delivery_arrival"]) == 1


@pytest.mark.parametrize("invalid", ["stock", "cross_event", "code", "capacity"])
def test_invalid_complete_plan_has_no_partial_world_effects(
    tmp_path: Path,
    delivery_template: Path,
    invalid: str,
) -> None:
    if invalid == "capacity":
        catalog = json.loads(delivery_template.read_text(encoding="utf-8"))
        next(prop for prop in catalog["events"][0]["props"] if prop["id"] == "bench")[
            "capacity"
        ] = 1000
        delivery_template.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if json.loads(body["messages"][0]["content"])["role"] != "administrator":
            return httpx.Response(503)
        event_id = json.loads(body["messages"][1]["content"])["world"]["event_id"]
        first = delivery_payload(source_id=f"{event_id}:store", destination_id=f"{event_id}:bench")
        second = dict(first)
        if invalid == "stock":
            second["quantity"] = 3
        elif invalid == "cross_event":
            second["source_id"] = "another-event:store"
        elif invalid == "code":
            second = {"kind": "run_code", "code": "raise RuntimeError('executed')"}
        else:
            second.update(item_kind="bench", quantity=1)
        payload = {
            "status": "accepted",
            "reason": "配送茶。",
            "alternative": "",
            "steps": [first, second],
        }
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=delivery_template,
            clock=ManualClock(),
            providers=AIProviders(UnconfiguredDecisionProvider(), provider, "fixture"),
            tick_interval_seconds=0.005,
        )
    ) as client:
        before = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter-invalid"},
        ).json()
        event_id = before["event_id"]
        assert (
            client.post(
                f"/v1/events/{event_id}/interventions",
                headers=AUTH,
                json={"request_id": "invalid-plan", "text": "请安排配送。"},
            ).status_code
            == 202
        )
        after = wait_for_request(client, event_id, "invalid-plan", "rejected")
        assert after["deliveries"] == []
        assert after["props"] == before["props"]
        assert after["supply_sources"] == before["supply_sources"]
        assert after["facts"] == before["facts"]
        assert after["m"]["value"] == before["m"]["value"]
        assert after["m"]["win_threshold"] == before["m"]["win_threshold"]
        assert after["m"]["loss_threshold"] == before["m"]["loss_threshold"]
        assert after["outcome"] == "challenge"
        request_state = next(
            item for item in after["interventions"] if item["request_id"] == "invalid-plan"
        )
        assert request_state["completed_steps"] == 0 and request_state["total_steps"] == 0
        assert request_state["alternatives"]


def test_public_request_survives_unexpected_external_error_and_explains_failure(
    tmp_path: Path,
    delivery_template: Path,
) -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("private diagnostic Authorization: Bearer admin-test-key")

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=delivery_template,
            clock=ManualClock(),
            providers=AIProviders(UnconfiguredDecisionProvider(), provider, "fixture"),
            tick_interval_seconds=0.005,
        )
    ) as client:
        before = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter-error"},
        ).json()
        event_id = before["event_id"]
        assert (
            client.post(
                f"/v1/events/{event_id}/interventions",
                headers=AUTH,
                json={"request_id": "external-error", "text": "请配送茶。"},
            ).status_code
            == 202
        )
        after = wait_for_request(client, event_id, "external-error", "rejected")
        state = next(
            item for item in after["interventions"] if item["request_id"] == "external-error"
        )
        assert "技术故障" in state["message"] and state["alternatives"]
        assert "private diagnostic" not in json.dumps(after) and "admin-test-key" not in json.dumps(
            after
        )
        assert after["supply_sources"] == before["supply_sources"] and after["deliveries"] == []
        assert after["facts"] == before["facts"]

        usage = [
            call
            for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if call["role"] == "administrator"
        ]
        assert len(usage) == 1 and usage[0]["requests"] == 1
        assert usage[0]["unknown_usage_requests"] == 1
        assert usage[0]["reported_tokens"] is None


@pytest.mark.parametrize("interruption", ["none", "pause", "cancel"])
def test_queued_request_is_fast_and_late_response_obeys_time_and_lifecycle(
    tmp_path: Path,
    delivery_template: Path,
    interruption: str,
) -> None:
    entered, release, returned = Event(), Event(), Event()
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if json.loads(body["messages"][0]["content"])["role"] != "administrator":
            return httpx.Response(503)
        bodies.append(body)
        entered.set()
        # A real remote service can finish a request after local cancellation.
        while not release.is_set():
            try:
                await asyncio.sleep(0.005)
            except asyncio.CancelledError:
                pass
        event_id = json.loads(body["messages"][1]["content"])["world"]["event_id"]
        payload = {
            "status": "accepted",
            "reason": "配送茶。",
            "alternative": "",
            "steps": [
                delivery_payload(source_id=f"{event_id}:store", destination_id=f"{event_id}:bench")
            ],
        }
        returned.set()
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=delivery_template,
            clock=clock,
            providers=AIProviders(UnconfiguredDecisionProvider(), provider, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=100,
        )
    ) as client:
        try:
            before = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "ordinary-afternoon", "request_id": "enter-slow-model"},
            ).json()
            event_id = before["event_id"]
            endpoint = f"/v1/events/{event_id}/interventions"
            command = {"request_id": "slow-plan", "text": "请配送茶。"}
            started = monotonic()
            queued = client.post(endpoint, headers=AUTH, json=command)
            assert monotonic() - started < 0.5
            assert queued.status_code == 202 and queued.json()["status"] == "queued"
            assert entered.wait(1)
            assert client.post(endpoint, headers=AUTH, json=command).status_code == 202
            clock.advance(2)
            waiting = wait_for_world_time(client, event_id, 2000)
            assert waiting["deliveries"] == []
            assert waiting["fact_version"] == before["fact_version"]
            if interruption == "pause":
                assert (
                    client.post(
                        "/v1/session/pause",
                        headers=AUTH,
                        json={"request_id": "pause-slow", "paused": True},
                    ).status_code
                    == 200
                )
            elif interruption == "cancel":
                stopped = client.post(
                    endpoint + "/slow-plan/cancel", headers=AUTH, json={"request_id": "cancel-slow"}
                )
                assert stopped.status_code == 200 and stopped.json()["status"] == "cancelled"
            release.set()
            assert returned.wait(1)
            if interruption == "none":
                executing = wait_for_request(client, event_id, "slow-plan", "executing")
                assert executing["deliveries"][0]["arrival_at_ms"] == 4000
                clock.advance(2)
                complete = wait_for_request(client, event_id, "slow-plan", "completed")
                assert complete["supply_sources"][0]["inventory"]["tea"] == 2
            else:
                sleep(0.05)
                after = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
                assert after["deliveries"] == []
                assert after["supply_sources"] == before["supply_sources"]
                assert after["facts"] == before["facts"]
                if interruption == "pause":
                    assert after["paused"] is True and after["epoch"] > before["epoch"]
            assert len(bodies) == 1
        finally:
            release.set()


def test_real_npc_conversation_during_planning_does_not_invalidate_unchanged_logistics(
    tmp_path: Path,
    delivery_template: Path,
) -> None:
    catalog = json.loads(delivery_template.read_text(encoding="utf-8"))
    for npc in catalog["events"][0]["npcs"]:
        if npc["id"] in {"lin", "chen"}:
            npc.update(x=430.0 if npc["id"] == "lin" else 450.0, y=360.0)
    delivery_template.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    admin_entered, release_admin = Event(), Event()
    admin_contexts: list[dict[str, Any]] = []
    spoken = False

    async def choose(request: httpx2.Request) -> httpx2.Response:
        nonlocal spoken
        body = json.loads(request.content)
        assert await asyncio.to_thread(admin_entered.wait, 3.0)
        options = body["questions"]["decision"]["criteria"]
        choice = "wait"
        if body["state"]["name"] == "林阿姨" and not spoken:
            choice = next(
                option
                for option in options
                if option.endswith(":chen") and option.startswith("talk:")
            )
            spoken = True
        return httpx2.Response(
            200,
            json={
                "model": "jev-1.13.0",
                "usage": {"input_tokens": 1, "output_tokens": 1},
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": choice,
                        "confidence": 1.0,
                        "probabilities": {
                            option: 1.0 if option == choice else 0.0 for option in options
                        },
                    }
                },
            },
        )

    async def complete(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        context = json.loads(body["messages"][1]["content"])
        if role == "administrator":
            admin_contexts.append(context)
            admin_entered.set()
            assert await asyncio.to_thread(release_admin.wait, 3.0)
            event_id = context["world"]["event_id"]
            payload: dict[str, Any] = {
                "status": "accepted",
                "reason": "从仓库配送茶。",
                "alternative": "",
                "steps": [
                    delivery_payload(
                        source_id=f"{event_id}:store", destination_id=f"{event_id}:bench"
                    )
                ],
            }
        elif role == "npc_dialogue":
            payload = {"text": "今天的天气挺舒服。"}
        else:
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    decision = JevDecisionProvider(
        ProviderConfig(
            api_key="jev-dialogue-test-key",
            base_url="https://jev.invalid",
            model="jev-1.13.0",
            max_attempts=1,
        ),
        transport=httpx2.MockTransport(choose),
    )
    language = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(complete),
    )
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=delivery_template,
            clock=clock,
            providers=AIProviders(decision, language, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=100,
        )
    ) as client:
        try:
            before = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "ordinary-afternoon", "request_id": "enter-concurrent-talk"},
            ).json()
            event_id = before["event_id"]
            assert (
                client.post(
                    f"/v1/events/{event_id}/interventions",
                    headers=AUTH,
                    json={"request_id": "talk-and-deliver", "text": "请给长椅配送茶。"},
                ).status_code
                == 202
            )
            assert admin_entered.wait(1)
            deadline = monotonic() + 3
            while monotonic() < deadline:
                current = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
                if current["dialogue_turns"]:
                    break
                sleep(0.005)
            else:
                raise AssertionError(f"NPC did not actually speak: {current}")
            assert current["dialogue_turns"][0]["text"] == "今天的天气挺舒服。"
            assert current["fact_version"] > admin_contexts[0]["world"]["fact_version"]
            assert current["props"] == before["props"]
            assert current["supply_sources"] == before["supply_sources"]
            release_admin.set()
            executing = wait_for_request(client, event_id, "talk-and-deliver", "executing")
            assert len(executing["deliveries"]) == 1
            # A concurrent scoring batch may briefly freeze shipping. Keep
            # advancing ordinary time after it settles instead of spending the
            # entire travel interval inside that hold and then stopping time.
            completed = executing
            for _ in range(50):
                expected_ms = completed["simulation_time_ms"] + 100
                clock.advance(0.1)
                completed = wait_for_world_time(client, event_id, expected_ms)
                if any(
                    item["request_id"] == "talk-and-deliver" and item["status"] == "completed"
                    for item in completed["interventions"]
                ):
                    break
            else:
                raise AssertionError(f"Concurrent delivery did not complete: {completed}")
            assert completed["deliveries"][0]["status"] == "delivered"
            assert completed["supply_sources"][0]["inventory"]["tea"] == 2
            assert len(admin_contexts) == 1
        finally:
            release_admin.set()


def test_destination_capacity_changed_during_planning_is_revalidated_before_any_new_step(
    tmp_path: Path,
    delivery_template: Path,
) -> None:
    catalog = json.loads(delivery_template.read_text(encoding="utf-8"))
    next(prop for prop in catalog["events"][0]["props"] if prop["id"] == "bench")["capacity"] = 999
    delivery_template.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    second_entered, release_second = Event(), Event()
    contexts: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if json.loads(body["messages"][0]["content"])["role"] != "administrator":
            return httpx.Response(503)
        context = json.loads(body["messages"][1]["content"])
        contexts.append(context)
        if context["request"]["request_id"] == "second-bench":
            second_entered.set()
            assert await asyncio.to_thread(release_second.wait, 3.0)
        event_id = context["world"]["event_id"]
        payload = {
            "status": "accepted",
            "reason": "配送一张长椅。",
            "alternative": "",
            "steps": [
                delivery_payload(
                    source_id=f"{event_id}:store",
                    destination_id=f"{event_id}:bench",
                    item_kind="bench",
                    quantity=1,
                )
            ],
        }
        return httpx.Response(
            200,
            json={
                "model": "admin-test-model",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="admin-test-key",
            base_url="https://admin.invalid/v1",
            model="admin-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=delivery_template,
            clock=clock,
            providers=AIProviders(UnconfiguredDecisionProvider(), provider, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=100,
        )
    ) as client:
        try:
            event_id = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "ordinary-afternoon", "request_id": "enter-changing-capacity"},
            ).json()["event_id"]
            endpoint = f"/v1/events/{event_id}/interventions"
            assert (
                client.post(
                    endpoint,
                    headers=AUTH,
                    json={"request_id": "first-bench", "text": "请配送一张长椅。"},
                ).status_code
                == 202
            )
            wait_for_request(client, event_id, "first-bench", "executing")
            assert (
                client.post(
                    endpoint,
                    headers=AUTH,
                    json={"request_id": "second-bench", "text": "再配送一张长椅。"},
                ).status_code
                == 202
            )
            assert second_entered.wait(1)
            assert (
                next(
                    stock
                    for stock in contexts[-1]["world"]["stocks"]
                    if stock["item_kind"] == "bench"
                )["quantity"]
                == 1
            )
            clock.advance(2)
            occupied = wait_for_request(client, event_id, "first-bench", "completed")
            assert (
                next(prop for prop in occupied["props"] if prop["id"].endswith(":bench"))[
                    "capacity"
                ]
                == 1000
            )
            release_second.set()
            rejected = wait_for_request(client, event_id, "second-bench", "rejected")
            state = next(
                item for item in rejected["interventions"] if item["request_id"] == "second-bench"
            )
            assert "容纳范围" in state["message"]
            assert len(rejected["deliveries"]) == 1
            assert rejected["supply_sources"] == occupied["supply_sources"]
            assert rejected["props"] == occupied["props"]
            assert rejected["facts"] == occupied["facts"]
        finally:
            release_second.set()
