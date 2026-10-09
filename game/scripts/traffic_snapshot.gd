extends RefCounted
## Validate only the public path data the scene actually renders.

static func parse(raw: Variant, width: float, height: float) -> Dictionary:
	if raw == null:
		return {"ok": true, "traffic": {}}
	if not raw is Dictionary or not raw.get("definition") is Dictionary or not raw.get("journeys") is Array:
		return {"ok": false}
	var definition: Dictionary = raw["definition"]
	if not definition.get("waypoints") is Array or not definition.get("passages") is Array:
		return {"ok": false}
	if definition["waypoints"].size() > 64 or definition["passages"].size() > 128 or raw["journeys"].size() > 2048:
		return {"ok": false}
	var points: Dictionary = {}
	for point in definition["waypoints"]:
		if not point is Dictionary or not _id(point.get("id")) or points.has(point["id"]):
			return {"ok": false}
		if not _number(point.get("x")) or not _number(point.get("y")) or float(point["x"]) < 0 or float(point["y"]) < 0 or float(point["x"]) > width or float(point["y"]) > height:
			return {"ok": false}
		points[point["id"]] = true
	var passages: Dictionary = {}
	for passage in definition["passages"]:
		if not passage is Dictionary or not _id(passage.get("id")) or passages.has(passage["id"]):
			return {"ok": false}
		if not _id(passage.get("a")) or not _id(passage.get("b")) or passage["a"] == passage["b"] or not points.has(passage["a"]) or not points.has(passage["b"]):
			return {"ok": false}
		if not _integer(passage.get("capacity")) or float(passage["capacity"]) < 1 or float(passage["capacity"]) > 20:
			return {"ok": false}
		passages[passage["id"]] = true
	var actors: Dictionary = {}
	for journey in raw["journeys"]:
		if not journey is Dictionary or not _id(journey.get("actor_id")) or actors.has(journey["actor_id"]):
			return {"ok": false}
		if not journey.get("actor_kind") in ["npc", "delivery", "notice"] or not journey.get("status") in ["scheduled", "waiting", "moving", "arrived", "stopped"]:
			return {"ok": false}
		if not journey.get("path") is Array or journey["path"].is_empty() or journey["path"].size() > 64:
			return {"ok": false}
		for node in journey["path"]:
			if not node is String or not points.has(node):
				return {"ok": false}
		if not _integer(journey.get("segment_index")) or float(journey["segment_index"]) < 0 or float(journey["segment_index"]) >= journey["path"].size():
			return {"ok": false}
		if journey["status"] == "moving" and int(journey["segment_index"]) + 1 >= journey["path"].size():
			return {"ok": false}
		if not _integer(journey.get("wait_ms")) or float(journey["wait_ms"]) < 0:
			return {"ok": false}
		actors[journey["actor_id"]] = true
	return {"ok": true, "traffic": raw.duplicate(true)}

static func _id(value: Variant) -> bool:
	return value is String and not value.is_empty() and value.length() <= 128

static func _number(value: Variant) -> bool:
	return (value is int or value is float) and is_finite(float(value))

static func _integer(value: Variant) -> bool:
	return _number(value) and float(value) == floor(float(value))
