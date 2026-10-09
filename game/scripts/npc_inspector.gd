extends VBoxContainer
signal npc_selected(npc_id: String)
const Style = preload("res://scripts/ui_style.gd")
const Snapshot = preload("res://scripts/event_snapshot.gd")

var _heading: Label
var _body: Label
var _people: OptionButton
var _identities: Array[String] = []

func _ready() -> void:
	custom_minimum_size.x = 285
	_heading = Style.label("走近一个人", 22)
	_heading.max_lines_visible = 2
	add_child(_heading)
	add_child(Style.label("点击庭院里的人物，了解眼前的生活。", 14, true))
	_people = OptionButton.new()
	_people.add_item("选择一位人物")
	_people.clip_text = true
	_people.fit_to_longest_item = false
	_people.item_selected.connect(func(index: int) -> void:
		if index > 0 and index <= _identities.size():
			npc_selected.emit(_identities[index - 1])
	)
	add_child(_people)
	var scroll := ScrollContainer.new()
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_child(scroll)
	_body = Style.label("尚未选择人物。", 15)
	_body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.add_child(_body)

func clear(message: String = "尚未选择人物。") -> void:
	_heading.text = "走近一个人"
	_heading.tooltip_text = ""
	_body.text = message
	if _people != null:
		_people.select(0)

func set_people(npcs: Array, selected_id: String) -> void:
	var ids: Array[String] = []
	for npc in npcs:
		ids.append(npc.id)
	if ids != _identities:
		_identities = ids
		_people.clear()
		_people.add_item("选择一位人物")
		for npc in npcs:
			_people.add_item("%s · %s" % [npc.name, npc.role])
	_people.select(_identities.find(selected_id) + 1)
	_people.disabled = npcs.is_empty()

func show_npc(npc: Snapshot.NPCData, full: bool, npc_names: Dictionary = {}) -> void:
	if npc == null:
		clear()
		return
	_heading.text = "%s · %s" % [npc.name, npc.role]
	_heading.tooltip_text = _heading.text
	_people.select(_identities.find(npc.id) + 1)
	var lines := PackedStringArray(["可观察", npc.activity, str(npc.observable.get("mood", "")), str(npc.observable.get("detail", ""))])
	if full:
		if not npc.traits.is_empty():
			lines.append("\n性格与处境")
			lines.append(_display_list(npc.traits, ""))
		lines.append("\n当前目标")
		lines.append(_display_list(npc.goals, "暂未记录目标。"))
		lines.append("\n当前意图")
		if npc.intent.is_empty():
			lines.append("等待自己的下一次决定。")
		else:
			var action: String = {"wait": "等候", "move": "前往", "use": "使用设施", "speak": "发起交谈", "respond": "回应"}.get(npc.intent.get("kind", ""), "继续当前行动")
			var target: String = str(npc.intent.get("target_id", "")) if npc.intent.get("target_id") != null else ""
			lines.append("%s %s" % [action, npc_names.get(target, "")])
		if not npc.needs.is_empty():
			lines.append("\n生活需要 · 游戏记录")
			for need in npc.needs:
				var label: String = {"fatigue": "疲劳", "hunger": "饥饿", "thirst": "口渴", "comfort": "舒适"}.get(need, need)
				lines.append("%s：%.0f" % [label, float(npc.needs[need])])
		lines.append("\n记忆 · 含来源")
		if npc.memories.is_empty():
			lines.append("暂未记录新的记忆。")
		for entry in npc.memories:
			if entry is Dictionary:
				var source: String = str(entry.get("source", "来源尚未记录"))
				var kind: String = {"experience": "亲历", "hearsay": "听闻（未独立核实）", "inference": "推断（并非确定事实）"}.get(str(entry.get("kind", "")), "记录")
				lines.append("• %s\n  %s · %s" % [entry.get("text", ""), kind, npc_names.get(source, source)])
		lines.append("\n关系 · 游戏记录")
		if npc.relations.is_empty():
			lines.append("暂未记录关系。")
		for id in npc.relations:
			var relation: Variant = npc.relations[id]
			if relation is Dictionary:
				lines.append("• %s：%s\n  信任记录：%s" % [npc_names.get(id, id), relation.get("description", "暂无说明"), relation.get("trust", "未评估")])
		lines.append("\n怀疑 · 游戏记录")
		lines.append("程度：%s" % npc.suspicion.get("level", "未评估"))
		var evidence: Array = npc.suspicion.get("evidence_ids", [])
		if evidence.is_empty():
			lines.append("尚无已记录证据。")
		for identity in evidence:
			lines.append("• %s" % npc_names.get(identity, identity))
	_body.text = "\n".join(lines)

func display_text() -> String:
	return _heading.text + "\n" + _body.text

func _display_list(items: Array, empty_text: String) -> String:
	if items.is_empty():
		return empty_text
	var lines := PackedStringArray()
	for item in items:
		lines.append("• " + str(item))
	return "\n".join(lines)
