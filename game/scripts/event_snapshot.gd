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

class PropData:
	extends RefCounted
	var id: String
	var kind: String
	var name: String
	var position: Vector2
	var capacity: int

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
var npcs: Array[NPCData] = []
var props: Array[PropData] = []
var dialogue: Array = []
var ai_status: Dictionary = {}
var full_view: bool = false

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
	snapshot.full_view = requested_full
	snapshot.ai_status = body["ai_status"].duplicate(true)
	snapshot.dialogue = body["dialogue"].duplicate(true)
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
		ids[raw["id"]] = true
		var prop := PropData.new()
		prop.id = raw["id"]
		prop.name = raw["name"]
		prop.kind = raw["kind"]
		prop.position = Vector2(float(raw["x"]), float(raw["y"]))
		prop.capacity = int(raw["capacity"])
		snapshot.props.append(prop)
	return {"ok": true, "snapshot": snapshot}

func find_npc(id: String) -> NPCData:
	for npc in npcs:
		if npc.id == id:
			return npc
	return null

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
	return true

static func _position(raw: Dictionary, width_value: float, height_value: float) -> bool:
	return _number(raw.get("x")) and _number(raw.get("y")) and float(raw["x"]) >= 0 and float(raw["x"]) <= width_value and float(raw["y"]) >= 0 and float(raw["y"]) <= height_value

static func _number(value: Variant) -> bool:
	return (value is float or value is int) and is_finite(float(value))

static func _integer(value: Variant) -> bool:
	return _number(value) and float(value) == floor(float(value)) and float(value) <= 9007199254740991.0

static func _invalid(message: String) -> Dictionary:
	return {"ok": false, "error": "服务快照不兼容：%s。当前事件未被覆盖。" % message}
