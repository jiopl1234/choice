extends RefCounted
## Display AI opinions beside frozen sources; never infer new facts or scores.

const DIMENSIONS := {"friendliness": "友善程度", "trust": "信任程度", "cooperation": "合作意愿"}
const EVALUATIONS := {"positive": "偏正向", "negative": "偏负向", "mixed": "正负并存", "unknown": "依据不明确"}

static func parse(raw: Variant, event_id: String, value: float, fact_version: int) -> Dictionary:
	if raw == null:
		return {"ok": true, "explanation": {}}
	if not raw is Dictionary or raw.get("version") != "source-bound-score-v2" or raw.get("event_id") != event_id:
		return {"ok": false}
	if not _text(raw.get("batch_id")) or not _text(raw.get("reason")) or not _number(raw.get("value")) or float(raw["value"]) != value:
		return {"ok": false}
	if not _integer(raw.get("epoch")) or int(raw["epoch"]) < 1 or not _integer(raw.get("fact_version")) or int(raw["fact_version"]) > fact_version:
		return {"ok": false}
	if not raw.get("assessments") is Array or raw["assessments"].is_empty() or raw["assessments"].size() > 12:
		return {"ok": false}
	if not raw.get("sources") is Array or not raw.get("member_contexts") is Array or raw["member_contexts"].size() > 100:
		return {"ok": false}
	var roster: Dictionary = {}
	for member in raw["member_contexts"]:
		if not member is Dictionary or not _text(member.get("npc_id")) or not _text(member.get("name")) or roster.has(member["npc_id"]):
			return {"ok": false}
		if not _strings(member.get("goals")) or not member.get("needs") is Dictionary or not member.get("relations") is Dictionary or not member.get("memories") is Array:
			return {"ok": false}
		roster[member["npc_id"]] = member["name"]
	var sources: Dictionary = {}
	for source in raw["sources"]:
		if not source is Dictionary or not _text(source.get("path")) or not source.get("record") is Dictionary:
			return {"ok": false}
		var record: Dictionary = source["record"]
		if not _text(record.get("id")) or not _text(record.get("text")) or not _text(record.get("kind")) or not record.get("public") is bool:
			return {"ok": false}
		if not _strings(record.get("source_ids")) or not _strings(record.get("npc_ids")) or not _integer(record.get("simulation_time_ms")):
			return {"ok": false}
		if source.has("memory_owner_npc_id") and (not roster.has(source["memory_owner_npc_id"]) or source.get("memory_owner_name") != roster[source["memory_owner_npc_id"]]):
			return {"ok": false}
		sources[record["id"]] = true
	for item in raw["assessments"]:
		if not item is Dictionary or not DIMENSIONS.has(item.get("dimension")) or not EVALUATIONS.has(item.get("evaluation")):
			return {"ok": false}
		if not _strings(item.get("npc_ids")) or not _strings(item.get("npc_names")) or not _strings(item.get("evidence_ids")):
			return {"ok": false}
		if item["npc_ids"].is_empty() or item["npc_ids"].size() != item["npc_names"].size() or item["evidence_ids"].size() > 6:
			return {"ok": false}
		for index in item["npc_ids"].size():
			if roster.get(item["npc_ids"][index]) != item["npc_names"][index]:
				return {"ok": false}
		for identity in item["evidence_ids"]:
			if not sources.has(identity):
				return {"ok": false}
	return {"ok": true, "explanation": raw.duplicate(true)}

static func describe(state: Dictionary) -> String:
	if state.is_empty():
		return "这次评价没有可展示的原始依据卡片。"
	var lines := PackedStringArray([
		"AI关系评价 · M %.2f" % float(state["value"]),
		"关系评价是 AI 的判断；下方资料保留评分当时的原文，不随之后的经历改写。",
	])
	var references: Dictionary = {}
	for index in state["sources"].size():
		var identity: String = state["sources"][index]["record"]["id"]
		if not references.has(identity):
			references[identity] = PackedStringArray()
		references[identity].append("[%d]" % (index + 1))
	for item in state["assessments"]:
		var citations := PackedStringArray()
		for identity in item["evidence_ids"]:
			citations.append_array(references[identity])
		lines.append("%s · %s%s\n依据：%s" % [
			"、".join(item["npc_names"]), DIMENSIONS[item["dimension"]], EVALUATIONS[item["evaluation"]],
			" ".join(citations) if not citations.is_empty() else "未列单独记录；结合下方成员背景或保留未知",
		])
	lines.append("\n原始资料")
	for index in state["sources"].size():
		var source: Dictionary = state["sources"][index]
		var record: Dictionary = source["record"]
		var owner: String = "私有记忆 · " + str(source["memory_owner_name"]) if source.has("memory_owner_npc_id") else ("公开记录" if record["public"] else "私有记录")
		var kind: String = {"inference": "个人推断（未证实）", "observation": "观察", "experience": "经历"}.get(record["kind"], "原始记录")
		lines.append("[%d] %s · %s\n%s" % [index + 1, owner, kind, record["text"]])
	lines.append("\n评分时的完整成员背景（含私有信息）")
	for member in state["member_contexts"]:
		lines.append(str(member["name"]) + "\n" + JSON.stringify(member, "  "))
	return "\n\n".join(lines)

static func _strings(value: Variant) -> bool:
	if not value is Array:
		return false
	for item in value:
		if not _text(item):
			return false
	return true

static func _text(value: Variant) -> bool:
	return value is String and not value.is_empty()

static func _number(value: Variant) -> bool:
	return (value is float or value is int) and is_finite(float(value))

static func _integer(value: Variant) -> bool:
	return _number(value) and float(value) >= 0 and float(value) == floor(float(value))
