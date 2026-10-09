"""The shipped ordinary scenes use the public catalog and persistent entry path."""

import json
from pathlib import Path

import pytest
from choice.app import create_app
from choice.templates import load_templates
from fastapi.testclient import TestClient

TOKEN = "catalog-validation-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_catalog_offers_different_daily_scenes_and_twenty_independent_people(
    tmp_path: Path,
) -> None:
    database = tmp_path / "world.sqlite3"
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        catalog = client.get("/v1/catalog", headers=AUTH).json()["events"]
        assert len(catalog) >= 3
        assert len({row["title"] for row in catalog}) == len(catalog)
        assert all(isinstance(row["generation_enabled"], bool) for row in catalog)
        baseline_counts = {
            "ordinary-afternoon": 3,
            "neighborhood-reading": 6,
            "street-tea-break": 20,
            "park-evening": 4,
        }
        baseline = [row for row in catalog if row["template_id"] in baseline_counts]
        assert {row["template_id"]: row["npc_count"] for row in baseline} == baseline_counts
        assert sum(row["npc_count"] for row in baseline) == 33
        assert all(not row["generation_enabled"] for row in baseline)
        additions = {
            "life-garden": 3,
            "social-courtyard": 3,
            "social-reading-room": 6,
            "narrow-path-tea": 2,
        }
        added = [row for row in catalog if row["template_id"] in additions]
        assert {row["template_id"]: row["npc_count"] for row in added} == additions
        assert sum(row["npc_count"] for row in added) == 14
        assert all(not row["generation_enabled"] for row in added)
        life = next(row for row in added if row["template_id"] == "life-garden")
        assert {"weather", "needs", "ecology"} <= {module["name"] for module in life["modules"]}
        assert {"transition_weather", "rest", "water_plant"} <= set(life["capabilities"])
        traffic = next(row for row in added if row["template_id"] == "narrow-path-tea")
        assert "traffic" in {module["name"] for module in traffic["modules"]}
        assert all(
            "social" in {module["name"] for module in row["modules"]}
            for row in added
            if row["template_id"].startswith("social-")
        )
        large = next(row for row in catalog if row["npc_count"] == 20)
        entered = []
        for row in catalog:
            if row["generation_enabled"]:
                continue
            response = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": row["template_id"], "request_id": row["template_id"]},
            )
            assert response.status_code == 201
            entered.append(
                client.get(
                    f"/v1/events/{response.json()['event_id']}/snapshot?view=full", headers=AUTH
                ).json()
            )
        assert len({event["region"] for event in entered}) >= 3
        people = [npc for event in entered for npc in event["npcs"]]
        memories = [memory for npc in people for memory in npc["memories"]]
        assert len({npc["id"] for npc in people}) == len(people)
        assert len({memory["id"] for memory in memories}) == len(memories)
        twenty = next(event for event in entered if event["template_id"] == large["template_id"])
        assert len(twenty["npcs"]) == 20
        assert len({tuple(npc["goals"]) for npc in twenty["npcs"]}) >= 10
        for event in entered:
            identifiers = {npc["id"] for npc in event["npcs"]}
            for npc in event["npcs"]:
                assert set(npc["relations"]) <= identifiers - {npc["id"]}
                assert all(
                    memory["id"].startswith(event["event_id"] + ":") for memory in npc["memories"]
                )
        assert client.post("/v1/session/shutdown", headers=AUTH).json() == {"saved": True}

    with TestClient(create_app(db_path=database, session_token=TOKEN)) as reopened:
        response = reopened.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": large["template_id"], "request_id": "revisit-twenty"},
        )
        assert response.status_code == 201
        assert response.json()["event_id"] == twenty["event_id"]
        saved = reopened.get(
            f"/v1/events/{twenty['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert saved["npcs"] == twenty["npcs"]
        assert saved["m"]["win_threshold"] == twenty["m"]["win_threshold"]
        assert saved["m"]["loss_threshold"] == twenty["m"]["loss_threshold"]


def configured_definition() -> dict[str, object]:
    definition = load_templates()["ordinary-afternoon"].model_dump(mode="json")
    definition.update(
        template_version="2.1",
        content_schema_version=1,
        time_of_day={"season": "秋", "day": 3, "hour": 15, "minute": 10},
        topics=["邻里相处", "茶歇"],
        capabilities=["move", "use", "speak", "respond", "delivery"],
        modules=[
            {"name": "movement", "version": "1", "dependencies": []},
            {"name": "facilities", "version": "1", "dependencies": ["movement"]},
            {"name": "conversation", "version": "1", "dependencies": ["movement"]},
            {
                "name": "delivery",
                "version": "1",
                "dependencies": ["movement", "facilities"],
            },
        ],
    )
    return definition


def test_configured_time_modules_and_multiple_memory_sources_enter_public_session(
    tmp_path: Path,
) -> None:
    definition = configured_definition()
    people = definition["npcs"]
    assert isinstance(people, list)
    people[0]["memories"].append(
        {
            "id": "lin-inference",
            "kind": "inference",
            "text": "陈立可能愿意一起整理茶桌，但这只是我的判断。",
            "source": "lin",
            "simulation_time_ms": 0,
            "evidence_ids": ["lin-memory-1", "chen"],
        }
    )
    path = tmp_path / "configured.json"
    path.write_text(json.dumps({"events": [definition]}, ensure_ascii=False), encoding="utf-8")
    with TestClient(
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN, template_path=path)
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "configured"},
        )
        assert entered.status_code == 201
        event_id = entered.json()["event_id"]
        snapshot = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        memory = snapshot["npcs"][0]["memories"][-1]
        assert memory["evidence_ids"] == [f"{event_id}:lin-memory-1", f"{event_id}:chen"]
        assert snapshot["npcs"][0]["relations"][f"{event_id}:chen"]["trust"] == 45.0
        assert snapshot["npcs"][1]["relations"][f"{event_id}:lin"]["trust"] == 55.0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"capabilities": ["teleport"]}, "capabilities"),
        ({"modules": [{"name": "weather", "version": "1", "dependencies": []}]}, "modules"),
        ({"modules": [{"name": "movement", "version": "2", "dependencies": []}]}, "version"),
        ({"modules": [{"name": "delivery", "version": "1", "dependencies": []}]}, "依赖"),
        ({"time_of_day": {"hour": 26}}, "hour"),
        ({"script": "set_m(100)"}, "script"),
        ({"content_schema_version": 2}, "content_schema_version"),
        ({"supply_sources": []}, "供给"),
    ],
)
def test_invalid_configuration_is_explained_before_session_creation(
    tmp_path: Path, change: dict[str, object], message: str
) -> None:
    definition = configured_definition()
    definition.update(change)
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps({"events": [definition]}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        create_app(
            db_path=tmp_path / "never-created.sqlite3", session_token=TOKEN, template_path=path
        )
    assert not (tmp_path / "never-created.sqlite3").exists()
