extends RefCounted
## Display AI opinions beside frozen sources; never infer new facts or scores.

const DIMENSIONS := {"friendliness": "友善程度", "trust": "信任程度", "cooperation": "合作意愿"}
const EVALUATIONS := {"positive": "偏正向", "negative": "偏负向", "mixed": "正负并存", "unknown": "依据不明确"}
const VERSIONS := ["source-bound-score-v2", "source-reviewed-score-v1"]
const BASIS_KINDS := {"direct_relationship_action": "实际人际行动", "actual_motive_or_history": "真实动机或历史", "background_only": "背景材料", "wrong_people_or_time": "人物或时间范围", "insufficient_or_ambiguous": "不足或有歧义"}

static func parse(raw: Variant, event_id: String, value: float, fact_version: int) -> Dictionary:
	if raw == null:
		return {"ok": true, "explanation": {}}
	if not raw is Dictionary or not VERSIONS.has(raw.get("version")) or raw.get("event_id") != event_id:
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
	var paths: Dictionary = {}
	for member in raw["member_contexts"]:
		if not member is Dictionary or not _text(member.get("npc_id")) or not _text(member.get("name")) or roster.has(member["npc_id"]):
			return {"ok": false}
		if not _strings(member.get("goals")) or not member.get("needs") is Dictionary or not member.get("relations") is Dictionary or not member.get("memories") is Array:
			return {"ok": false}
		roster[member["npc_id"]] = member["name"]
		paths["/members/%d" % (roster.size() - 1)] = {"kind": "member_context", "id": member["npc_id"]}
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
		if paths.has(source["path"]):
			return {"ok": false}
		paths[source["path"]] = {"kind": "evidence", "id": record["id"]}
	for item in raw["assessments"]:
		if not item is Dictionary or not DIMENSIONS.has(item.get("dimension")) or not EVALUATIONS.has(item.get("evaluation")):
			return {"ok": false}
		if not _strings(item.get("npc_ids")) or not _strings(item.get("npc_names")) or not _strings(item.get("evidence_ids")):
			return {"ok": false}
		if item["npc_ids"].is_empty() or item["npc_ids"].size() != item["npc_names"].size() or item["evidence_ids"].size() > 6:
			return {"ok": false}
		var member_ids: Dictionary = {}
		for index in item["npc_ids"].size():
			if member_ids.has(item["npc_ids"][index]) or roster.get(item["npc_ids"][index]) != item["npc_names"][index]:
				return {"ok": false}
			member_ids[item["npc_ids"][index]] = true
		for identity in item["evidence_ids"]:
			if not sources.has(identity):
				return {"ok": false}
	if raw["version"] == "source-reviewed-score-v1" and not _review_valid(raw, paths):
		return {"ok": false}
	return {"ok": true, "explanation": raw.duplicate(true)}

static func _references_valid(references: Variant, paths: Dictionary, limit: int) -> bool:
	if not references is Array or references.size() > limit:
		return false
	var seen: Array = []
	for reference in references:
		if not reference is Dictionary or not _text(reference.get("id")) or not _strings(reference.get("paths")) or reference["paths"].is_empty():
			return false
		var identity: Dictionary = {"kind": reference.get("kind"), "id": reference["id"]}
		if seen.has(identity):
			return false
		seen.append(identity)
		for path in reference["paths"]:
			if paths.get(path) != identity:
				return false
	return true

static func _review_identity(checks: Dictionary, prior: Dictionary, identity: String, item: Dictionary, polarity: String, source: Dictionary) -> String:
	var members: Array = item["npc_ids"].duplicate()
	members.sort()
	var key := JSON.stringify([item["dimension"], polarity, members, source["kind"], source["id"]])
	# New snapshots reuse the first identical claim. Older snapshots may retain
	# a separate check, which must still be validated rather than bypassed.
	if checks.has(identity):
		prior[key] = identity
	return prior.get(key, "")

static func _same_members(left: Variant, right: Array) -> bool:
	if not _strings(left) or left.size() != right.size():
		return false
	var first: Array = left.duplicate()
	var second: Array = right.duplicate()
	first.sort()
	second.sort()
	return first == second

static func _review_valid(raw: Dictionary, paths: Dictionary) -> bool:
	var review: Variant = raw.get("source_review")
	if not review is Dictionary or review.get("scope") != "declared_directional_sources_only" or review.get("opinions_are_not_fact_certificates") != true or not review.get("checks") is Dictionary:
		return false
	var checks: Dictionary = review["checks"]
	var used_checks: Dictionary = {}
	var prior: Dictionary = {}
	for index in raw["assessments"].size():
		var item: Dictionary = raw["assessments"][index]
		for polarity in ["positive", "negative", "context"]:
			if not _references_valid(item.get(polarity + "_sources"), paths, 6):
				return false
			if polarity == "context":
				continue
			for source_index in item[polarity + "_sources"].size():
				var source: Dictionary = item[polarity + "_sources"][source_index]
				var identity := _review_identity(checks, prior, "a%02d-%s.s%d" % [index, polarity, source_index], item, polarity, source)
				var check: Variant = checks.get(identity)
				if not check is Dictionary or check.get("status") != "supported" or not BASIS_KINDS.has(check.get("basis_kind")) or not _references_valid(check.get("basis_sources"), paths, 4):
					return false
				var claim: Variant = check.get("claim")
				if not claim is Dictionary or claim.get("id") != identity or claim.get("dimension") != item["dimension"] or claim.get("polarity") != polarity or not _same_members(claim.get("npc_ids"), item["npc_ids"]) or claim.get("selected_sources") != [{"kind": source["kind"], "id": source["id"]}]:
					return false
				used_checks[identity] = true
		if item["evaluation"] in ["positive", "mixed"] and item["positive_sources"].is_empty():
			return false
		if item["evaluation"] in ["negative", "mixed"] and item["negative_sources"].is_empty():
			return false
	return checks.size() == used_checks.size() and review.get("status") == ("supported" if not used_checks.is_empty() else "not_applicable")

static func describe(state: Dictionary) -> String:
	if state.is_empty():
		return "这次评价没有可展示的原始依据卡片。"
	var lines := PackedStringArray([
		"AI关系评价 · M %.2f" % float(state["value"]),
		"关系评价是 AI 的判断；下方资料保留评分当时的原文，不随之后的经历改写。",
	])
	var references: Dictionary = {}
	var path_labels: Dictionary = {}
	for index in state["sources"].size():
		var identity: String = state["sources"][index]["record"]["id"]
		if not references.has(identity):
			references[identity] = PackedStringArray()
		references[identity].append("[%d]" % (index + 1))
		path_labels[state["sources"][index]["path"]] = "[%d]" % (index + 1)
	for index in state["member_contexts"].size():
		path_labels["/members/%d" % index] = "成员背景：" + str(state["member_contexts"][index]["name"])
	var reviewed: bool = state["version"] == "source-reviewed-score-v1"
	var prior: Dictionary = {}
	if reviewed:
		lines.append("正负依据已逐项复核（AI意见）；这只核对所列来源，不证明整体 M 准确。" if state["source_review"]["status"] == "supported" else "未列正负方向来源，本次未触发逐项复核；M 仍是 AI意见。")
	for assessment_index in state["assessments"].size():
		var item: Dictionary = state["assessments"][assessment_index]
		var citations := PackedStringArray()
		for identity in item["evidence_ids"]:
			citations.append_array(references[identity])
		lines.append("%s · %s%s\n依据：%s" % [
			"、".join(item["npc_names"]), DIMENSIONS[item["dimension"]], EVALUATIONS[item["evaluation"]],
			" ".join(citations) if not citations.is_empty() else "未列单独记录；结合下方成员背景或保留未知",
		])
		if reviewed:
			for polarity in ["positive", "negative", "context"]:
				lines.append("%s：%s" % [{"positive": "正向依据", "negative": "负向依据", "context": "背景或限制"}[polarity], _source_labels(item[polarity + "_sources"], path_labels)])
				if polarity != "context":
					for source_index in item[polarity + "_sources"].size():
						var checks: Dictionary = state["source_review"]["checks"]
						var identity := _review_identity(checks, prior, "a%02d-%s.s%d" % [assessment_index, polarity, source_index], item, polarity, item[polarity + "_sources"][source_index])
						var check: Dictionary = checks[identity]
						lines.append("第%d项来源复核：支持 · %s；复核引用：%s" % [source_index + 1, BASIS_KINDS[check["basis_kind"]], _source_labels(check["basis_sources"], path_labels)])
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

static func _source_labels(sources: Array, path_labels: Dictionary) -> String:
	var labels := PackedStringArray()
	for source in sources:
		for path in source["paths"]:
			labels.append(path_labels[path])
	return " ".join(labels) if not labels.is_empty() else "未列"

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
