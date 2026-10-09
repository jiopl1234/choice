extends VBoxContainer
signal template_selected(index: int)
signal event_selected(event_id: String)

const Style = preload("res://scripts/ui_style.gd")
var _catalogue: Array = []
var _catalogue_box: VBoxContainer
var _saved_box: VBoxContainer
var _status: Label
var _busy: bool = false

func _ready() -> void:
	custom_minimum_size.x = 230
	add_child(Style.label("日常事件", 23))
	add_child(Style.label("选择一处生活，观察人与人之间。", 14, true))
	_status = Style.label("等待连接…", 14, true)
	add_child(_status)
	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	add_child(scroll)
	var list := VBoxContainer.new()
	list.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.add_child(list)
	list.add_child(Style.label("可进入的事件", 15, true))
	_catalogue_box = VBoxContainer.new()
	list.add_child(_catalogue_box)
	list.add_child(HSeparator.new())
	list.add_child(Style.label("已经发生的生活", 15, true))
	_saved_box = VBoxContainer.new()
	list.add_child(_saved_box)

func set_catalogue(events: Array) -> void:
	_catalogue = events
	_clear(_catalogue_box)
	for index in events.size():
		var row: Dictionary = events[index]
		var card := VBoxContainer.new()
		var button := Button.new()
		button.text = str(row["title"])
		button.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		button.custom_minimum_size.y = 48
		button.disabled = _busy
		button.pressed.connect(func() -> void: template_selected.emit(index))
		card.add_child(button)
		card.add_child(Style.label(str(row["description"]), 14, true))
		var preparation: String = "AI 准备与初评后进入" if row.get("generation_enabled", false) == true else "首次进入后保存"
		card.add_child(Style.label("%d 位人物 · %s" % [int(row["npc_count"]), preparation], 13, true))
		_catalogue_box.add_child(card)
	_status.text = "%d 个日常场景" % events.size()

func set_saved(events: Array) -> void:
	_clear(_saved_box)
	if events.is_empty():
		_saved_box.add_child(Style.label("进入事件后，会在这里留下记录。", 14, true))
	for row in events:
		var outcome: String = str(row.get("outcome", "challenge"))
		var badge: String = {"challenge": "观察中", "success": "成功已保留", "failure": "只读档案"}.get(outcome, outcome)
		var button := Button.new()
		button.text = "%s\n%s" % [row["title"], badge]
		var runtime: Variant = row.get("runtime")
		if runtime is Dictionary and runtime.get("cadence") in ["background", "success"]:
			var cadence: String = "成功后低频生活" if runtime["cadence"] == "success" else "后台低频生活"
			button.text += "\n" + cadence
			var lag: Variant = runtime.get("lag_ms")
			if (lag is int or lag is float) and is_finite(float(lag)) and float(lag) >= 0:
				button.text += " · 模型等待 %d 秒" % int(float(lag) / 1000)
			var last_update: Variant = runtime.get("last_semantic_update_ms")
			var simulated: Variant = row.get("simulation_time_ms")
			if (last_update is int or last_update is float) and (simulated is int or simulated is float) and is_finite(float(last_update)) and is_finite(float(simulated)):
				button.text += "\n距上次生活变化 %d 秒" % int(max(0.0, float(simulated) - float(last_update)) / 1000)
			if runtime.get("message") is String:
				button.tooltip_text = cadence + " · " + runtime["message"]
		button.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
		button.custom_minimum_size.y = 56
		button.disabled = _busy
		button.pressed.connect(func() -> void: event_selected.emit(str(row["event_id"])))
		_saved_box.add_child(button)

func set_busy(busy: bool) -> void:
	_busy = busy
	for node in find_children("*", "Button", true, false):
		(node as Button).disabled = busy

func _clear(container: Control) -> void:
	for child in container.get_children():
		container.remove_child(child)
		child.queue_free()
