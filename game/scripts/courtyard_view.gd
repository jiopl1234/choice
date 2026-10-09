extends Control
signal npc_selected(npc_id: String)
const Snapshot = preload("res://scripts/event_snapshot.gd")
const Style = preload("res://scripts/ui_style.gd")
const WORLD_SIZE := Vector2(900, 600)

var _snapshot: Snapshot
var _selected_id: String = ""
var _scale: float = 1.0
var _origin := Vector2.ZERO

func _ready() -> void:
	custom_minimum_size = Vector2(500, 345)
	size_flags_horizontal = Control.SIZE_EXPAND_FILL
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
	resized.connect(queue_redraw)

func show_snapshot(snapshot: Snapshot) -> void:
	_snapshot = snapshot
	queue_redraw()

func select_npc(id: String) -> void:
	_selected_id = id
	queue_redraw()

func _draw() -> void:
	_scale = min(size.x / WORLD_SIZE.x, size.y / WORLD_SIZE.y)
	_origin = (size - WORLD_SIZE * _scale) / 2.0
	draw_set_transform(_origin, 0.0, Vector2.ONE * _scale)
	draw_style_box(Style.box(Color("e5ecd8"), 20, Color("d3dec7")), Rect2(Vector2.ZERO, WORLD_SIZE))
	# Architectural decoration; interactive props below all come from the service.
	draw_rect(Rect2(45, 48, 810, 76), Color("e2d8c4"))
	draw_rect(Rect2(45, 48, 810, 10), Color("b6b99a"))
	for x in range(75, 850, 110):
		draw_style_box(Style.box(Color("9cae9d"), 6, Color("839681")), Rect2(x, 69, 52, 34))
	draw_style_box(Style.box(Color("f5f0dd"), 16, Color("d3cfb5")), Rect2(70, 275, 760, 120))
	draw_style_box(Style.box(Color("f5f0dd"), 16, Color("d3cfb5")), Rect2(400, 132, 100, 420))
	for point in [Vector2(110, 185), Vector2(780, 205), Vector2(135, 485), Vector2(785, 505)]:
		draw_circle(point + Vector2(0, 18), 38, Color("c9d4b7"))
		draw_rect(Rect2(point - Vector2(4, 0), Vector2(8, 30)), Color("8b8063"))
		draw_circle(point - Vector2(0, 10), 34, Color("91b292"))
		draw_circle(point - Vector2(15, 19), 20, Color("a9c49d"))
	_text(Vector2(28, 30), "午间庭院", 19, Style.MUTED)
	if _snapshot == null:
		_text(Vector2(260, 325), "从左侧选择一个日常事件", 24, Style.MUTED)
		return
	for prop in _snapshot.props:
		_draw_prop(prop)
	for npc in _snapshot.npcs:
		_draw_npc(npc)
	draw_set_transform(Vector2.ZERO)

func _draw_prop(prop: Snapshot.PropData) -> void:
	var p := prop.position
	match prop.kind:
		"bench", "seat", "seating":
			draw_rect(Rect2(p + Vector2(-27, -9), Vector2(54, 15)), Color("a48159"))
			draw_line(p + Vector2(-26, -14), p + Vector2(26, -14), Color("7d674c"), 5)
			draw_line(p + Vector2(-20, 5), p + Vector2(-20, 14), Color("7d674c"), 4)
			draw_line(p + Vector2(20, 5), p + Vector2(20, 14), Color("7d674c"), 4)
		"garden", "planter", "flowerbed":
			draw_style_box(Style.box(Color("b1c895"), 8, Color("9b855e"), 3), Rect2(p - Vector2(30, 16), Vector2(60, 32)))
			for offset in [-18, 0, 18]:
				draw_circle(p + Vector2(offset, -2), 6, Color("ddab87"))
		"table":
			draw_circle(p + Vector2(0, 5), 26, Color("c8b991"))
			draw_circle(p, 26, Color("dfd0ab"))
		_:
			draw_style_box(Style.box(Color("c3ccbc"), 8, Color("9aac9b")), Rect2(p - Vector2(22, 20), Vector2(44, 40)))
	_text(p + Vector2(-45, 36), prop.name, 14, Style.MUTED)

func _draw_npc(npc: Snapshot.NPCData) -> void:
	var p := npc.position
	draw_set_transform(_origin + p * _scale, 0.0, Vector2.ONE * _scale)
	draw_circle(Vector2(0, 15), 16, Color(0.3, 0.4, 0.27, 0.13))
	if npc.id == _selected_id:
		draw_arc(Vector2(0, 4), 26, 0, TAU, 32, Style.GREEN, 3)
	draw_style_box(Style.box(npc.color, 9, npc.color.darkened(0.15)), Rect2(-12, -3, 24, 25))
	draw_circle(Vector2(0, -13), 11, Color("e5bd97"))
	draw_arc(Vector2(0, -17), 10, PI, TAU, 16, Color("675a45"), 5)
	draw_circle(Vector2(-3, -13), 1, Style.INK)
	draw_circle(Vector2(3, -13), 1, Style.INK)
	_text(Vector2(-38, 42), npc.name, 16, Style.INK)
	_text(Vector2(-55, 62), npc.activity.left(14), 12, Style.MUTED)
	draw_set_transform(_origin, 0.0, Vector2.ONE * _scale)

func _text(at: Vector2, value: String, font_size: int, color: Color) -> void:
	draw_string(get_theme_default_font(), at, value, HORIZONTAL_ALIGNMENT_LEFT, -1, font_size, color)

func _gui_input(event: InputEvent) -> void:
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT and event.pressed and _snapshot != null:
		var local_position: Vector2 = (event.position - _origin) / _scale
		for index in range(_snapshot.npcs.size() - 1, -1, -1):
			var npc: Snapshot.NPCData = _snapshot.npcs[index]
			if npc.position.distance_to(local_position) <= 30:
				npc_selected.emit(npc.id)
				accept_event()
				return
