extends VBoxContainer
const Style = preload("res://scripts/ui_style.gd")
const Snapshot = preload("res://scripts/event_snapshot.gd")

var _heading: Label
var _body: Label

func _ready() -> void:
	custom_minimum_size.x = 285
	_heading = Style.label("走近一个人", 22)
	add_child(_heading)
	add_child(Style.label("点击庭院里的人物，了解眼前的生活。", 14, true))
	var scroll := ScrollContainer.new()
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_child(scroll)
	_body = Style.label("尚未选择人物。", 15)
	_body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.add_child(_body)

func clear(message: String = "尚未选择人物。") -> void:
	_heading.text = "走近一个人"
	_body.text = message

func show_npc(npc: Snapshot.NPCData, full: bool, npc_names: Dictionary = {}) -> void:
	if npc == null:
		clear()
		return
	_heading.text = "%s · %s" % [npc.name, npc.role]
	var lines := PackedStringArray(["可观察", npc.activity, str(npc.observable.get("mood", "")), str(npc.observable.get("detail", ""))])
	if full:
		lines.append("\n当前目标")
		lines.append(_display_list(npc.goals, "暂未记录目标。"))
		lines.append("\n记忆 · 含来源")
		if npc.memories.is_empty():
			lines.append("暂未记录新的记忆。")
		for entry in npc.memories:
			if entry is Dictionary:
				var source: String = str(entry.get("source", "来源尚未记录"))
				var kind: String = {"experience": "亲历", "hearsay": "听闻", "inference": "推断"}.get(str(entry.get("kind", "")), "记录")
				lines.append("• %s\n  %s · %s" % [entry.get("text", ""), kind, source])
		lines.append("\n关系 · 游戏记录")
		if npc.relations.is_empty():
			lines.append("暂未记录关系。")
		for id in npc.relations:
			var relation: Variant = npc.relations[id]
			if relation is Dictionary:
				lines.append("• %s：%s\n  信任记录：%s" % [npc_names.get(id, id), relation.get("description", "暂无说明"), relation.get("trust", "未评估")])
		lines.append("\n怀疑 · 游戏记录")
		lines.append("程度：%s\n证据：%s" % [npc.suspicion.get("level", "未评估"), str(npc.suspicion.get("evidence_ids", []))])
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
