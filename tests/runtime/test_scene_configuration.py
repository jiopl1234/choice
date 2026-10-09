"""Configured regions must survive the public session projection to the renderer."""

import json
from pathlib import Path

import pytest
from choice.app import create_app
from fastapi.testclient import TestClient


@pytest.mark.parametrize("side", [1.0, 4000.0, 10000.0])
def test_public_snapshot_describes_the_whole_configured_region(tmp_path: Path, side: float) -> None:
    source = Path(__file__).resolve().parents[2] / "backend/choice/data/ordinary_day.json"
    catalog = json.loads(source.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    scene["region"] = "可以完整观察的社区活动区"
    scene["width"] = side
    scene["height"] = side
    for actor in scene["npcs"] + scene["props"] + scene.get("supply_sources", []):
        actor["x"] = actor["x"] / 900.0 * side
        actor["y"] = actor["y"] / 600.0 * side
    scene["npcs"][0]["x"] = side
    configured = tmp_path / "catalog.json"
    configured.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token="region-test",
            template_path=configured,
        )
    ) as client:
        response = client.post(
            "/v1/events",
            headers={"Authorization": "Bearer region-test"},
            json={"template_id": scene["template_id"], "request_id": "enter-region"},
        )
        assert response.status_code == 201
        view = response.json()
        assert view["region"] == scene["region"]
        assert view["width"] == side
        assert view["height"] == side
        assert view["npcs"][0]["x"] == side
