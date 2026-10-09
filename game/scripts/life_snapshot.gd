extends RefCounted
## Public conditions only. NPC needs and local knowledge stay in the inspector.

const KINDS := {"clear": "晴天", "cloudy": "多云", "light_rain": "小雨"}

static func parse(raw: Variant) -> Dictionary:
	if raw == null:
		return {"ok": true, "life": {}}
	if not raw is Dictionary:
		return {"ok": false}
	var weather: Variant = raw.get("weather")
	if weather != null:
		if not weather is Dictionary or not KINDS.has(weather.get("kind")):
			return {"ok": false}
		for field in ["cloud", "rain", "warmth"]:
			if not _number(weather.get(field), 1):
				return {"ok": false}
	var transition: Variant = raw.get("transition")
	if transition != null:
		if not transition is Dictionary or not KINDS.has(transition.get("from_kind")) or not KINDS.has(transition.get("to_kind")) or not transition.get("status") in ["scheduled", "active", "completed", "cancelled"]:
			return {"ok": false}
		for field in ["starts_at_ms", "ends_at_ms", "duration_ms", "elapsed_ms"]:
			if not _integer(transition.get(field)):
				return {"ok": false}
		if int(transition["duration_ms"]) < 1 or int(transition["elapsed_ms"]) > int(transition["duration_ms"]):
			return {"ok": false}
	var shelters: Variant = raw.get("shelters", [])
	var rests: Variant = raw.get("rest_actions", [])
	var plants: Variant = raw.get("plants", [])
	var care: Variant = raw.get("care_actions", [])
	if raw.get("season") != null and not raw["season"] in ["春", "夏", "秋", "冬"]:
		return {"ok": false}
	if not shelters is Array or shelters.size() > 100 or not rests is Array or rests.size() > 1000 or not plants is Array or plants.size() > 100 or not care is Array or care.size() > 1000:
		return {"ok": false}
	for shelter in shelters:
		if not shelter is Dictionary or not _text(shelter.get("facility_id")) or not _text(shelter.get("zone_id")):
			return {"ok": false}
	for rest in rests:
		if not _valid_process(rest):
			return {"ok": false}
	for plant in plants:
		if not plant is Dictionary or not _text(plant.get("id")) or not _text(plant.get("facility_id")) or not _number(plant.get("moisture"), 100) or not plant.get("appearance") in ["dry", "balanced", "wet"]:
			return {"ok": false}
	for action in care:
		if not _valid_process(action) or not _text(action.get("plant_id")):
			return {"ok": false}
	return {"ok": true, "life": {"weather": weather.duplicate(true) if weather != null else null, "transition": transition.duplicate(true) if transition != null else null, "shelters": shelters.duplicate(true), "rest_actions": rests.duplicate(true), "plants": plants.duplicate(true), "care_actions": care.duplicate(true), "season": raw.get("season")}}

static func _valid_process(value: Variant) -> bool:
	if not value is Dictionary or not _text(value.get("id")) or not _text(value.get("npc_id")) or not _text(value.get("facility_id")) or not value.get("status") in ["active", "completed", "interrupted"]:
		return false
	return _integer(value.get("elapsed_ms")) and _integer(value.get("duration_ms")) and int(value["duration_ms"]) > 0 and int(value["elapsed_ms"]) <= int(value["duration_ms"])

static func describe(state: Dictionary, names: Dictionary, now_ms: int) -> String:
	if state.is_empty():
		return "本事件尚未启用环境与生活模块。"
	var lines := PackedStringArray()
	if state.get("season") != null:
		lines.append("季节：" + str(state["season"]))
	var weather: Variant = state.get("weather")
	if weather != null:
		lines.append("%s · 云量 %d%% · 雨量 %d%% · 暖意 %d%%" % [KINDS[weather["kind"]], roundi(float(weather["cloud"]) * 100), roundi(float(weather["rain"]) * 100), roundi(float(weather["warmth"]) * 100)])
	var transition: Variant = state.get("transition")
	if transition != null:
		var status: String = {"scheduled": "前兆酝酿中", "active": "逐渐变化中", "completed": "变化已完成", "cancelled": "未发生的变化已取消"}[transition["status"]]
		if transition["status"] == "scheduled":
			status += " · 约 %.1f 秒后开始" % (max(0, int(transition["starts_at_ms"]) - now_ms) / 1000.0)
		lines.append("%s → %s · %s" % [KINDS[transition["from_kind"]], KINDS[transition["to_kind"]], status])
	var shelters := PackedStringArray()
	for shelter in state.get("shelters", []):
		shelters.append(str(names.get(shelter["facility_id"], "遮蔽设施")))
	if not shelters.is_empty():
		lines.append("可避雨处：" + "、".join(shelters))
	var activity := PackedStringArray()
	for rest in state.get("rest_actions", []):
		activity.append("%s · %s · %s %.1f / %.1f 秒" % [str(names.get(rest["npc_id"], "人物")), str(names.get(rest["facility_id"], "设施")), {"active": "正在休息", "completed": "休息完成", "interrupted": "休息中断"}[rest["status"]], float(rest["elapsed_ms"]) / 1000.0, float(rest["duration_ms"]) / 1000.0])
	for plant in state.get("plants", []):
		activity.insert(0, "%s · 土壤%s · 湿润度 %.1f" % [str(names.get(plant["facility_id"], "共同植物")), {"dry": "偏干", "balanced": "适中", "wet": "偏湿"}[plant["appearance"]], float(plant["moisture"])])
	for action in state.get("care_actions", []):
		activity.insert(0, "%s · %s · %.1f / %.1f 秒" % [str(names.get(action["npc_id"], "人物")), {"active": "正在浇水", "completed": "浇水完成", "interrupted": "浇水中断"}[action["status"]], float(action["elapsed_ms"]) / 1000.0, float(action["duration_ms"]) / 1000.0])
	lines = activity + lines
	return "\n".join(lines) if not lines.is_empty() else "尚无公开的环境变化或休息过程。"

static func _text(value: Variant) -> bool:
	return value is String and not value.is_empty() and value.length() <= 128

static func _number(value: Variant, upper: float) -> bool:
	return (value is float or value is int) and is_finite(float(value)) and float(value) >= 0 and float(value) <= upper

static func _integer(value: Variant) -> bool:
	return _number(value, 9.0e15) and float(value) == floor(float(value))
