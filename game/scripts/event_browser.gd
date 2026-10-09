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
		card.add_child(Style.label("%d 位人物 · 首次进入后保存" % int(row["npc_count"]), 13, true))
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
