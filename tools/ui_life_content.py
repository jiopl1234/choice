"""Legal authored weather content for the offline, visible client check."""

from typing import Any


def weather_scene(base: dict[str, Any]) -> dict[str, Any]:
    base.pop("traffic")
    base["modules"] = [item for item in base["modules"] if item["name"] != "traffic"]
    base["modules"].append({"name": "weather", "dependencies": ["movement", "facilities"]})
    base["capabilities"].append("transition_weather")
    base.update(
        template_id="ui-weather",
        title="有屋檐的普通下午 · 开发验证",
        description="云层慢慢聚拢，邻居可以继续自己的事，也可以自行去屋檐下歇歇。",
    )
    base["npcs"][0].update(x=650.0, y=300.0)
    base["npcs"][1].update(x=100.0, y=100.0)
    base["props"][1]["name"] = "有屋檐的休息处"
    base["life"] = {
        "weather": {
            "initial": {
                "kind": "clear",
                "cloud": 0.1,
                "rain": 0.0,
                "warmth": 0.6,
                "source_id": "local-weather",
            },
            "zones": [
                {
                    "id": "closed-room",
                    "min_x": 0.0,
                    "min_y": 0.0,
                    "max_x": 200.0,
                    "max_y": 180.0,
                    "exposure": "indoor",
                    "sky_visible": False,
                },
                {
                    "id": "bench-roof",
                    "min_x": 420.0,
                    "min_y": 150.0,
                    "max_x": 620.0,
                    "max_y": 400.0,
                    "exposure": "roofed",
                    "sky_visible": True,
                },
            ],
            "shelters": [{"facility_id": "right-seat", "zone_id": "bench-roof"}],
            "sources": [
                {
                    "id": "local-weather",
                    "name": "本地云层系统",
                    "allowed_profile_ids": ["clouds", "rain"],
                }
            ],
            "profiles": [
                {
                    "id": "clouds",
                    "from_kind": "clear",
                    "to_kind": "cloudy",
                    "precursor_ms": 2000,
                    "duration_ms": 5000,
                    "target_cloud": 0.8,
                    "target_rain": 0.0,
                    "target_warmth": 0.55,
                },
                {
                    "id": "rain",
                    "from_kind": "cloudy",
                    "to_kind": "light_rain",
                    "precursor_ms": 2000,
                    "duration_ms": 5000,
                    "target_cloud": 0.9,
                    "target_rain": 0.3,
                    "target_warmth": 0.5,
                },
            ],
        }
    }
    return base


def garden_scene(base: dict[str, Any]) -> dict[str, Any]:
    scene = weather_scene(base)
    scene.update(
        template_id="ui-life",
        title="歇一会儿，浇一盆花 · 开发验证",
        description="一位邻居在屋檐下休息，另一位等真实的水与工具送来后再照料花坛。",
    )
    scene["npcs"][0].update(
        x=520.0,
        y=250.0,
        goals=["先歇一会儿再继续自己的事"],
        needs={"thirst": 60.0, "fatigue": 80.0, "comfort": 40.0},
    )
    scene["npcs"][1].update(
        x=660.0,
        y=350.0,
        goals=["等水与工具到齐，再照料这盆共享植物"],
        needs={"thirst": 20.0, "fatigue": 20.0, "comfort": 60.0},
    )
    scene["props"][1]["capacity"] = 1
    scene["props"].append(
        {
            "id": "flowerbed",
            "kind": "flowerbed",
            "name": "共享花坛",
            "x": 660.0,
            "y": 350.0,
            "capacity": 1,
            "inventory": {"water": 0, "watering_can": 0},
        }
    )
    scene["supply_sources"][0]["inventory"].update(water=2, watering_can=1)
    scene["modules"].extend(
        [
            {"name": "needs", "dependencies": ["movement", "facilities", "conversation"]},
            {"name": "ecology", "dependencies": ["movement", "facilities", "delivery"]},
        ]
    )
    scene["capabilities"].extend(["rest", "water_plant"])
    scene["life"]["needs"] = {
        "rest_profiles": [
            {
                "id": "short-rest",
                "facility_ids": ["right-seat"],
                "duration_ms": 8000,
                "fatigue_recovery_per_minute": 30.0,
                "comfort_recovery_per_minute": 6.0,
            }
        ]
    }
    scene["life"]["ecology"] = {
        "plants": [
            {
                "id": "shared-plant",
                "facility_id": "flowerbed",
                "initial_moisture": 20.0,
                "water_loss_per_minute": 0.2,
                "rain_gain_per_minute": 2.0,
                "moisture_gain_per_water_unit": 30.0,
                "care_duration_ms": 5000,
            }
        ]
    }
    return scene
