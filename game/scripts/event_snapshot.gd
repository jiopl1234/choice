extends RefCounted
## Parse authority fields strictly before anything reaches a scene.

class NPCData:
	extends RefCounted
	var id: String
	var name: String
	var role: String
	var position: Vector2
	var activity: String
	var color: Color
	var observable: Dictionary
	var memories: Array = []
	var goals: Array = []
	var relations: Dictionary = {}
	var suspicion: Dictionary = {}
	var needs: Dictionary = {}
	var traits: Array = []
	var intent: Dictionary = {}

class PropData:
	extends RefCounted
	var id: String
	var kind: String
	var name: String
	var position: Vector2
	var capacity: int
	var occupants: Array = []
	var inventory: Dictionary = {}

var event_id: String
var title: String
var description: String
var region: String
var width: float
var height: float
var outcome: String
var simulation_mode: String
var paused: bool
var simulation_time_ms: int
var epoch: int
var revision: int
var session_revision: int = 0
var focus_event_id: String = ""
var m_value: float
var win_threshold: float
var loss_threshold: float
var m_pending: bool
var m_reason: String
var m_explanation: Dictionary = {}
var npcs: Array[NPCData] = []
var props: Array[PropData] = []
var dialogue: Array = []
var ai_status: Dictionary = {}
var full_view: bool = false
var interventions: Array = []
var deliveries: Array = []
var supply_sources: Array = []
var facts: Array = []
var outcome_reason: String = ""
var archive: Dictionary = {}
var runtime: Dictionary = {}
var traffic: Dictionary = {}
var social: Dictionary = {}
var life: Dictionary = {}
var archive_versioning: Dictionary = {}

static func parse(body: Dictionary, requested_full: bool) -> Dictionary:
	for field in ["event_id", "title", "description", "region", "outcome", "simulation_mode"]:
		if not body.get(field) is String:
			return _invalid("事件字段 %s 缺失或类型不正确" % field)
	if str(body["event_id"]).is_empty() or str(body["event_id"]).length() > 256:
		return _invalid("事件身份无效")
	for field in ["width", "height"]:
		if not _number(body.get(field)) or float(body[field]) < 1 or float(body[field]) > 10000:
			return _invalid("区域尺寸无效")
	var width_value: float = float(body["width"])
	var height_value: float = float(body["height"])
	if not body["outcome"] in ["challenge", "success", "failure"]:
		return _invalid("未知事件结果")
	if not body["simulation_mode"] in ["foreground", "background", "stopped"]:
		return _invalid("未知事件运行模式")
	if not body.get("paused") is bool:
		return _invalid("暂停状态缺失")
	for field in ["simulation_time_ms", "epoch", "revision"]:
		if not _integer(body.get(field)) or float(body[field]) < 0:
			return _invalid("事件版本或时钟字段 %s 无效" % field)
	if body.has("session_revision") and (not _integer(body["session_revision"]) or float(body["session_revision"]) < 0):
		return _invalid("会话版本字段无效")
	if body.get("focus_event_id") != null and not body.get("focus_event_id") is String:
		return _invalid("聚焦事件身份无效")
	var raw_m: Variant = body.get("m")
	if not raw_m is Dictionary:
		return _invalid("M 状态缺失")
	for field in ["value", "win_threshold", "loss_threshold"]:
		if not _number(raw_m.get(field)) or float(raw_m[field]) < 0 or float(raw_m[field]) > 100:
			return _invalid("M 或阈值无效")
	if float(raw_m["loss_threshold"]) >= float(raw_m["win_threshold"]):
		return _invalid("失败阈值必须小于成功阈值")
	if not raw_m.get("pending") is bool or not raw_m.get("reason") is String:
		return _invalid("M 评估状态无效")
	if not body.get("npcs") is Array or not body.get("props") is Array or not body.get("dialogue") is Array or not body.get("ai_status") is Dictionary:
		return _invalid("事件角色、设施、对话或模型状态无效")
	var raw_ai: Dictionary = body["ai_status"]
	if not raw_ai.get("mode") in ["unconfigured", "live", "fixture"] or not raw_ai.get("status") is String or not raw_ai.get("message") is String:
		return _invalid("模型可用状态无效")
	if body["npcs"].size() > 200 or body["props"].size() > 500:
		return _invalid("场景对象数量超出客户端边界")
	if not _valid_lifecycle(body, width_value, height_value):
		return _invalid("干预、配送或结局记录无效")
	if not _valid_runtime(body.get("runtime", {})):
		return _invalid("事件生活频率或等待状态无效")
	if not _valid_versioning(body.get("archive_versioning", {})):
		return _invalid("存档版本或继续条件无效")
	var parsed_traffic: Dictionary = preload("res://scripts/traffic_snapshot.gd").parse(body.get("traffic"), width_value, height_value)
	if not parsed_traffic["ok"]:
		return _invalid("通路、容量或行程状态无效")
	var parsed_social: Dictionary = preload("res://scripts/social_snapshot.gd").parse(body.get("social"), width_value, height_value)
	if not parsed_social["ok"]:
		return _invalid("邀请、承诺或设施规则无效")
	var parsed_life: Dictionary = preload("res://scripts/life_snapshot.gd").parse(body.get("life"))
	if not parsed_life["ok"]:
		return _invalid("天气或生活过程无效")
	var snapshot := new()
	snapshot.event_id = body["event_id"]
	snapshot.title = body["title"]
	snapshot.description = body["description"]
	snapshot.region = body["region"]
	snapshot.width = width_value
	snapshot.height = height_value
	snapshot.outcome = body["outcome"]
	snapshot.simulation_mode = body["simulation_mode"]
	snapshot.paused = body["paused"]
	snapshot.simulation_time_ms = int(body["simulation_time_ms"])
	snapshot.epoch = int(body["epoch"])
	snapshot.revision = int(body["revision"])
	snapshot.session_revision = int(body.get("session_revision", 0))
	snapshot.focus_event_id = str(body["focus_event_id"]) if body.get("focus_event_id") is String else ""
	snapshot.m_value = float(raw_m["value"])
	snapshot.win_threshold = float(raw_m["win_threshold"])
	snapshot.loss_threshold = float(raw_m["loss_threshold"])
	snapshot.m_pending = raw_m["pending"]
	snapshot.m_reason = raw_m["reason"]
	if requested_full:
		var explanation: Dictionary = preload("res://scripts/score_explanation.gd").parse(raw_m.get("explanation"), body["event_id"], snapshot.m_value, int(body.get("fact_version", 0)))
		if not explanation["ok"]:
			return _invalid("M 评分依据无效或与当前分数不符")
		snapshot.m_explanation = explanation["explanation"]
	snapshot.full_view = requested_full
	snapshot.ai_status = body["ai_status"].duplicate(true)
	snapshot.dialogue = body["dialogue"].duplicate(true)
	snapshot.interventions = body.get("interventions", []).duplicate(true)
	snapshot.deliveries = body.get("deliveries", []).duplicate(true)
	snapshot.supply_sources = body.get("supply_sources", []).duplicate(true)
	snapshot.facts = body.get("facts", []).duplicate(true)
	snapshot.outcome_reason = str(body["outcome_reason"]) if body.get("outcome_reason") is String else ""
	snapshot.archive = body["archive"].duplicate(true) if body.get("archive") is Dictionary else {}
	snapshot.runtime = body.get("runtime", {}).duplicate(true)
	snapshot.traffic = parsed_traffic["traffic"]
	snapshot.social = parsed_social["social"]
	snapshot.life = parsed_life["life"]
	snapshot.archive_versioning = body.get("archive_versioning", {}).duplicate(true)
	var ids: Dictionary = {}
	for raw in body["npcs"]:
		if not raw is Dictionary or not _valid_actor(raw, width_value, height_value):
			return _invalid("人物信息或坐标无效")
		if ids.has(raw["id"]):
			return _invalid("人物身份重复")
		ids[raw["id"]] = true
		var npc := NPCData.new()
		npc.id = raw["id"]
		npc.name = raw["name"]
		npc.role = raw["role"]
		npc.position = Vector2(float(raw["x"]), float(raw["y"]))
		npc.activity = raw["activity"]
		npc.color = Color.from_string(raw["color"], Color("577d72"))
		npc.observable = raw["observable"].duplicate(true)
		if requested_full:
			for key in ["memories", "goals"]:
				if not raw.get(key) is Array:
					return _invalid("完整视图缺少人物 %s" % key)
			for key in ["relations", "suspicion"]:
				if not raw.get(key) is Dictionary:
					return _invalid("完整视图缺少人物 %s" % key)
			if not _valid_private(raw):
				return _invalid("完整视图的记忆、关系或目标字段无效")
			npc.memories = raw["memories"].duplicate(true)
			npc.goals = raw["goals"].duplicate(true)
			npc.relations = raw["relations"].duplicate(true)
			npc.suspicion = raw["suspicion"].duplicate(true)
			npc.needs = raw.get("needs", {}).duplicate(true)
			npc.traits = raw.get("traits", []).duplicate(true)
			npc.intent = raw["intent"].duplicate(true) if raw.get("intent") is Dictionary else {}
		snapshot.npcs.append(npc)
	ids.clear()
	for raw in body["props"]:
		if not raw is Dictionary:
			return _invalid("设施字段无效")
		for field in ["id", "name", "kind"]:
			if not raw.get(field) is String or str(raw[field]).is_empty():
				return _invalid("设施身份或类型无效")
		if ids.has(raw["id"]) or not _position(raw, width_value, height_value) or not _integer(raw.get("capacity")) or float(raw["capacity"]) < 0:
			return _invalid("设施坐标、身份或容量无效")
		if not _strings(raw.get("occupants", [])) or not raw.get("inventory", {}) is Dictionary:
			return _invalid("设施占用或库存无效")
		for item in raw.get("inventory", {}):
			if not item is String or not _integer(raw["inventory"][item]) or float(raw["inventory"][item]) < 0:
				return _invalid("设施库存数量无效")
		ids[raw["id"]] = true
		var prop := PropData.new()
		prop.id = raw["id"]
		prop.name = raw["name"]
		prop.kind = raw["kind"]
		prop.position = Vector2(float(raw["x"]), float(raw["y"]))
		prop.capacity = int(raw["capacity"])
		prop.occupants = raw.get("occupants", []).duplicate()
		prop.inventory = raw.get("inventory", {}).duplicate()
		snapshot.props.append(prop)
	return {"ok": true, "snapshot": snapshot}

func find_npc(id: String) -> NPCData:
	for npc in npcs:
		if npc.id == id:
			return npc
	return null

static func _valid_versioning(raw: Variant) -> bool:
	if not raw is Dictionary:
		return false
	if raw.is_empty():
		return true
	if raw.get("format_version") != 2 or not raw.get("history_status") in ["recorded", "legacy_unknown"]:
		return false
	if not raw.get("continuation_status") in ["ready", "decision_required", "missing_dependencies", "archived"]:
		return false
	if not raw.get("message") is String or str(raw["message"]).length() > 8000:
		return false
	if not _integer(raw.get("policy_revision")) or float(raw["policy_revision"]) < 0:
		return false
	if not raw.get("dependencies") is Array or raw["dependencies"].size() > 100 or not raw.get("model_policy") is Dictionary:
		return false
	for dependency in raw["dependencies"]:
		if not dependency is Dictionary or not dependency.get("name") is String:
			return false
		if not dependency.get("status") in ["available", "missing", "unknown"]:
			return false
		if dependency.get("version") != null and not dependency.get("version") is String:
			return false
	return true

static func _valid_actor(raw: Dictionary, width_value: float, height_value: float) -> bool:
	for field in ["id", "name", "role", "activity", "color"]:
		if not raw.get(field) is String:
			return false
	if str(raw["id"]).is_empty() or not _position(raw, width_value, height_value) or not raw.get("observable") is Dictionary:
		return false
	return raw["observable"].get("mood") is String and raw["observable"].get("detail") is String

static func _valid_private(raw: Dictionary) -> bool:
	for memory in raw["memories"]:
		if not memory is Dictionary:
			return false
		for field in ["id", "text", "source"]:
			if not memory.get(field) is String:
				return false
		if not memory.get("kind") in ["experience", "hearsay", "inference"] or not _integer(memory.get("simulation_time_ms")) or float(memory["simulation_time_ms"]) < 0:
			return false
	for goal in raw["goals"]:
		if not goal is String:
			return false
	for id in raw["relations"]:
		var relation: Variant = raw["relations"][id]
		if not id is String or not relation is Dictionary or not _number(relation.get("trust")) or not relation.get("description") is String:
			return false
	var suspicion: Dictionary = raw["suspicion"]
	if not _number(suspicion.get("level")) or not suspicion.get("evidence_ids") is Array:
		return false
	for evidence_id in suspicion["evidence_ids"]:
		if not evidence_id is String:
			return false
	if not raw.get("needs", {}) is Dictionary or not _strings(raw.get("traits", [])):
		return false
	for need in raw.get("needs", {}):
		if not need is String or not _number(raw["needs"][need]) or float(raw["needs"][need]) < 0 or float(raw["needs"][need]) > 100:
			return false
	var intent: Variant = raw.get("intent")
	if intent != null:
		if not intent is Dictionary or not intent.get("kind") is String or not intent.get("status") in ["active", "waiting", "completed"]:
			return false
		if intent.get("target_id") != null and not intent.get("target_id") is String:
			return false
		if not _integer(intent.get("started_at_ms")) or float(intent["started_at_ms"]) < 0:
			return false
	return true

static func _valid_lifecycle(body: Dictionary, width_value: float, height_value: float) -> bool:
	if not body.get("facts", []) is Array:
		return false
	for fact in body.get("facts", []):
		if not fact is Dictionary:
			return false
		for field in ["id", "kind", "text", "source"]:
			if not fact.get(field) is String:
				return false
		if not _integer(fact.get("simulation_time_ms")) or float(fact["simulation_time_ms"]) < 0:
			return false
	for key in ["interventions", "deliveries", "supply_sources"]:
		if not body.get(key, []) is Array or body.get(key, []).size() > 2000:
			return false
	for row in body.get("interventions", []):
		if not row is Dictionary or not row.get("request_id") is String or not row.get("message") is String:
			return false
		if not row.get("status") in ["queued", "planning", "executing", "completed", "rejected", "cancelled", "unavailable"] or not _strings(row.get("alternatives", [])):
			return false
		if row.has("can_cancel") and not row["can_cancel"] is bool:
			return false
		for field in ["completed_steps", "total_steps"]:
			if not _integer(row.get(field)) or float(row[field]) < 0:
				return false
		if float(row["completed_steps"]) > float(row["total_steps"]):
			return false
	for row in body.get("deliveries", []):
		if not row is Dictionary or not _position(row, width_value, height_value):
			return false
		for field in ["id", "request_id", "source_id", "destination_id", "item_kind"]:
			if not row.get(field) is String:
				return false
		if not row.get("status") in ["in_transit", "delivered", "cancelled"] or not _integer(row.get("quantity")) or float(row["quantity"]) < 1:
			return false
		for field in ["departed_at_ms", "arrival_at_ms"]:
			if not _integer(row.get(field)) or float(row[field]) < 0:
				return false
		if float(row["arrival_at_ms"]) < float(row["departed_at_ms"]):
			return false
	for row in body.get("supply_sources", []):
		if not row is Dictionary or not row.get("id") is String or not row.get("name") is String or not _position(row, width_value, height_value):
			return false
		for key in ["inventory", "reserved"]:
			if not row.get(key) is Dictionary:
				return false
			for item in row[key]:
				if not item is String or not _integer(row[key][item]) or float(row[key][item]) < 0:
					return false
	if body.get("outcome_reason") != null and not body.get("outcome_reason") is String:
		return false
	var record: Variant = body.get("archive")
	if record != null:
		if not record is Dictionary or not record.get("cause") in ["ordinary_failure", "manipulation_detected"] or not record.get("reason") is String:
			return false
		if not _integer(record.get("simulation_time_ms")) or float(record["simulation_time_ms"]) < 0 or not record.get("batch_id") is String:
			return false
	return true

static func _valid_runtime(raw: Variant) -> bool:
	if not raw is Dictionary:
		return false
	if raw.is_empty():
		return true
	if not raw.get("cadence") in ["foreground", "background", "success", "stopped"] or not raw.get("waiting") is bool or not raw.get("message") is String:
		return false
	for key in ["decision_interval_ms", "queued_calls", "active_calls", "last_semantic_update_ms", "lag_ms"]:
		if not _integer(raw.get(key)) or float(raw[key]) < 0:
			return false
	return true

static func _strings(items: Variant) -> bool:
	if not items is Array:
		return false
	for item in items:
		if not item is String:
			return false
	return true

static func _position(raw: Dictionary, width_value: float, height_value: float) -> bool:
	return _number(raw.get("x")) and _number(raw.get("y")) and float(raw["x"]) >= 0 and float(raw["x"]) <= width_value and float(raw["y"]) >= 0 and float(raw["y"]) <= height_value

static func _number(value: Variant) -> bool:
	return (value is float or value is int) and is_finite(float(value))

static func _integer(value: Variant) -> bool:
	return _number(value) and float(value) == floor(float(value)) and float(value) <= 9007199254740991.0

static func _invalid(message: String) -> Dictionary:
	return {"ok": false, "error": "服务快照不兼容：%s。当前事件未被覆盖。" % message}
