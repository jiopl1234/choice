extends RefCounted
## Only the public social projection enters the shared activity panel.

const COLLECTIONS := ["notices", "invitations", "responses", "commitments", "discussions", "proposals", "ballots", "rules", "resource_use"]
const STATUSES := {
	"notices": ["in_transit", "posted", "cancelled", "blocked"],
	"invitations": ["publishing", "open", "active", "closed", "cancelled", "blocked"],
	"commitments": ["promised", "performing", "fulfilled", "withdrawn", "interrupted", "unfulfilled"],
	"discussions": ["publishing", "nominating", "voting", "awaiting_authorization", "active", "rejected", "expired", "cancelled", "blocked"],
	"resource_use": ["queued", "using", "released", "expired", "cancelled", "skipped"]
}

static func parse(raw: Variant, width: float, height: float) -> Dictionary:
	if raw == null:
		return {"ok": true, "social": {}}
	if not raw is Dictionary:
		return {"ok": false}
	var result: Dictionary = {}
	for collection in COLLECTIONS:
		if not raw.get(collection) is Array or raw[collection].size() > 10000:
			return {"ok": false}
		var ids: Dictionary = {}
		var rows: Array = []
		for entry in raw[collection]:
			if not entry is Dictionary or not _text(entry.get("id"), 128) or ids.has(entry["id"]):
				return {"ok": false}
			ids[entry["id"]] = true
			if STATUSES.has(collection) and not entry.get("status") in STATUSES[collection]:
				return {"ok": false}
			if not _valid_entry(collection, entry, width, height):
				return {"ok": false}
			rows.append(entry.duplicate(true))
		result[collection] = rows
	return {"ok": true, "social": result}

static func _valid_entry(collection: String, row: Dictionary, width: float, height: float) -> bool:
	var required: Array = {
		"notices": ["source_id", "facility_id", "subject_id"],
		"invitations": ["notice_id", "facility_id", "title", "topic"],
		"responses": ["invitation_id", "npc_id"],
		"commitments": ["invitation_id", "promisor_id", "facility_id"],
		"discussions": ["notice_id", "resource_id", "owner_id", "topic"],
		"proposals": ["discussion_id", "proposer_id"],
		"ballots": ["discussion_id", "npc_id"],
		"rules": ["resource_id", "discussion_id", "proposal_id", "authorized_by"],
		"resource_use": ["resource_id", "npc_id"]
	}[collection]
	for field in required:
		if not _text(row.get(field)):
			return false
	if collection == "notices":
		return _number(row.get("x"), width) and _number(row.get("y"), height) and row.get("kind") in ["invitation", "resource_discussion", "cancellation"]
	if collection == "invitations":
		if not row.get("audience_ids") is Array or row["audience_ids"].size() > 200:
			return false
		for identity in row["audience_ids"]:
			if not _text(identity, 128):
				return false
		for field in ["response_deadline_at_ms", "starts_at_ms", "ends_at_ms"]:
			if row.get(field) != null and not _integer(row[field]):
				return false
	if collection == "responses":
		return row.get("choice") in ["accepted", "declined"] and _integer(row.get("simulation_time_ms"))
	if collection == "commitments":
		return _integer(row.get("required_stay_ms")) and int(row["required_stay_ms"]) > 0 and _integer(row.get("progress_ms")) and int(row["progress_ms"]) <= int(row["required_stay_ms"])
	if collection in ["rules", "proposals"]:
		return _integer(row.get("turn_ms")) and int(row["turn_ms"]) > 0
	if collection == "ballots":
		return row.get("choice") in ["support", "oppose_all", "abstain"] and (row.get("choice") != "support" or _text(row.get("proposal_id"), 128))
	if collection == "resource_use":
		for field in ["sequence", "expires_at_ms"]:
			if row.get(field) != null and not _integer(row[field]):
				return false
	return true

static func describe(state: Dictionary, names: Dictionary, now_ms: int) -> String:
	if state.is_empty():
		return "本事件尚未启用社会活动。"
	var lines := PackedStringArray()
	for notice in state["notices"]:
		if notice["status"] in ["in_transit", "blocked"]:
			lines.append("公告 → %s：%s" % [_name(names, notice["facility_id"], "设施"), "递送途中，尚未发布" if notice["status"] == "in_transit" else "递送受阻，尚未发布"])
	for invitation in state["invitations"]:
		var status: String = {"publishing": "等待公告送达", "open": "自愿回应中", "active": "活动进行中", "closed": "已结束", "cancelled": "已取消", "blocked": "尚未发布"}[invitation["status"]]
		lines.append("%s · %s · %s" % [invitation["title"], _name(names, invitation["facility_id"], "设施"), status])
		var responses: Dictionary = {}
		for response in state["responses"]:
			if response["invitation_id"] == invitation["id"]:
				responses[response["npc_id"]] = response["choice"]
		var people := PackedStringArray()
		for identity in invitation["audience_ids"]:
			var answer: String = {"accepted": "愿意参加", "declined": "婉拒"}.get(responses.get(identity, ""), "尚未回应")
			people.append("%s：%s" % [_name(names, identity, "人物"), answer])
		if not people.is_empty():
			lines.append("  " + "；".join(people))
	for commitment in state["commitments"]:
		var status: String = {"promised": "已承诺，尚未履行", "performing": "正在实际履行", "fulfilled": "已履行", "withdrawn": "主动撤回", "interrupted": "履行中断", "unfulfilled": "未能履行"}[commitment["status"]]
		lines.append("%s · %s · 已停留 %.1f / %.1f 秒" % [_name(names, commitment["promisor_id"], "人物"), status, float(commitment["progress_ms"]) / 1000.0, float(commitment["required_stay_ms"]) / 1000.0])
	for discussion in state["discussions"]:
		var status: String = {"publishing": "等待公告", "nominating": "提出方案", "voting": "自愿表态", "awaiting_authorization": "等待管理者授权", "active": "规则已生效", "rejected": "未获授权", "expired": "期限已到", "cancelled": "已取消", "blocked": "尚未发布"}[discussion["status"]]
		lines.append("%s · %s · 管理者：%s" % [discussion["topic"], status, _name(names, discussion["owner_id"], "设施管理者")])
		for ballot in state["ballots"]:
			if ballot["discussion_id"] == discussion["id"]:
				lines.append("  %s：%s" % [_name(names, ballot["npc_id"], "人物"), {"support": "支持所选方案", "oppose_all": "反对现有方案", "abstain": "弃权"}[ballot["choice"]]])
	var current := PackedStringArray()
	for rule in state["rules"]:
		current.append("%s · 先到先用，每轮 %.1f 秒 · 已由 %s 授权" % [_name(names, rule["resource_id"], "设施"), float(rule["turn_ms"]) / 1000.0, _name(names, rule["authorized_by"], "管理者")])
	for use in state["resource_use"]:
		if use["status"] in ["queued", "using"]:
			var status: String = "等候空位" if use["status"] == "queued" else "实际使用中"
			if use["status"] == "using" and use.get("expires_at_ms") != null:
				status += " · 剩余 %.1f 秒" % (max(0, int(use["expires_at_ms"]) - now_ms) / 1000.0)
			current.append("%s → %s：%s" % [_name(names, use["npc_id"], "人物"), _name(names, use["resource_id"], "设施"), status])
	lines = current + lines
	return "\n".join(lines) if not lines.is_empty() else "尚无公开邀请、协商或共同规则。"

static func _name(names: Dictionary, identity: String, fallback: String) -> String:
	return str(names.get(identity, fallback))

static func _text(value: Variant, limit: int = 4000) -> bool:
	return value is String and not value.is_empty() and value.length() <= limit

static func _number(value: Variant, upper: float) -> bool:
	return (value is float or value is int) and is_finite(float(value)) and float(value) >= 0 and float(value) <= upper

static func _integer(value: Variant) -> bool:
	return _number(value, 9.0e15) and float(value) == floor(float(value))
