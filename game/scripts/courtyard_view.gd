extends Control
signal npc_selected(npc_id: String)
const Snapshot = preload("res://scripts/event_snapshot.gd")
const Style = preload("res://scripts/ui_style.gd")
const NPC_HIT_RADIUS: float = 24.0

var _snapshot: Snapshot
var _selected_id: String = ""
var _hovered_id: String = ""
var _world_rect := Rect2()
var _scale: float = 1.0

func _ready() -> void:
	custom_minimum_size = Vector2(500, 290)
	mouse_exited.connect(func() -> void:
		_hovered_id = ""
		queue_redraw()
	)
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

func _update_geometry() -> void:
	var dimensions: Vector2 = Vector2(_snapshot.width, _snapshot.height) if _snapshot != null else Vector2(900, 600)
	# Labels near the lower boundary move above their marker, leaving more room
	# for the world while preserving fixed screen-size targets at every edge.
	var available := Vector2(max(1.0, size.x - 104.0), max(1.0, size.y - 86.0))
	_scale = min(available.x / dimensions.x, available.y / dimensions.y)
	var extent: Vector2 = dimensions * _scale
	_world_rect = Rect2(Vector2(52, 50) + (available - extent) / 2.0, extent)

func _map(position_in_world: Vector2) -> Vector2:
	return _world_rect.position + position_in_world * _scale

func render_observation() -> Dictionary:
	_update_geometry()
	var targets: Array = []
	var visible_count: int = 0
	if _snapshot != null:
		var canvas := Rect2(Vector2.ZERO, size)
		for npc in _snapshot.npcs:
			var at := _map(npc.position)
			var hit_rect := Rect2(at - Vector2.ONE * NPC_HIT_RADIUS, Vector2.ONE * NPC_HIT_RADIUS * 2.0)
			var visible: bool = canvas.encloses(hit_rect)
			if visible:
				visible_count += 1
			targets.append({"id": npc.id, "position": get_global_transform() * at, "radius": NPC_HIT_RADIUS, "visible": visible})
	return {"npc_targets": targets, "visible_npc_count": visible_count, "all_npc_targets_visible": _snapshot != null and visible_count == _snapshot.npcs.size(), "facility_text": _facility_text()}

func _facility_text() -> String:
	var lines := PackedStringArray()
	if _snapshot != null:
		for prop in _snapshot.props:
			if prop.kind in ["bench", "seat", "seating"]:
				lines.append("%s：%d/%d 席使用中" % [prop.name, prop.occupants.size(), prop.capacity])
			if prop.inventory.has("tea"):
				lines.append("%s：茶水 %d 份" % [prop.name, int(prop.inventory["tea"])])
	return "  ·  ".join(lines)

func _draw() -> void:
	_update_geometry()
	draw_style_box(Style.box(Color("e5ecd8"), 20, Color("d3dec7")), _world_rect)
	_draw_decoration()
	if _snapshot == null:
		_text(Vector2(90, size.y / 2), "从左侧选择一个日常事件", 22, Style.MUTED)
		return
	for prop in _snapshot.props:
		_draw_prop(prop)
	for source in _snapshot.supply_sources:
		_draw_supply(source)
	for delivery in _snapshot.deliveries:
		if delivery["status"] == "in_transit":
			_draw_delivery(delivery)
	for npc in _snapshot.npcs:
		_draw_npc(npc)
	draw_set_transform(Vector2.ZERO)
	_text(Vector2(12, 22), _facility_text(), 13, Style.MUTED, max(1.0, size.x - 24))

func _relative_rect(x: float, y: float, width: float, height: float) -> Rect2:
	return Rect2(_world_rect.position + _world_rect.size * Vector2(x, y), _world_rect.size * Vector2(width, height))

func _draw_decoration() -> void:
	# Decoration follows the displayed region; authority props retain their own
	# positions. No decorative dimensions impose a second 900×600 world.
	draw_rect(_relative_rect(0.05, 0.08, 0.9, 0.127), Color("e2d8c4"))
	draw_rect(_relative_rect(0.05, 0.08, 0.9, 0.017), Color("b6b99a"))
	for index in 7:
		draw_style_box(Style.box(Color("9cae9d"), 5, Color("839681")), _relative_rect(0.085 + index * 0.12, 0.115, 0.06, 0.057))
	draw_style_box(Style.box(Color("f5f0dd"), 14, Color("d3cfb5")), _relative_rect(0.08, 0.46, 0.84, 0.2))
	draw_style_box(Style.box(Color("f5f0dd"), 14, Color("d3cfb5")), _relative_rect(0.444, 0.22, 0.111, 0.7))
	var radius: float = clamp(min(_world_rect.size.x, _world_rect.size.y) * 0.065, 3.0, 28.0)
	for fraction in [Vector2(0.122, 0.31), Vector2(0.867, 0.342), Vector2(0.15, 0.808), Vector2(0.872, 0.842)]:
		var p: Vector2 = _world_rect.position + _world_rect.size * fraction
		draw_circle(p + Vector2(0, radius * 0.5), radius * 1.1, Color("c9d4b7"))
		draw_rect(Rect2(p - Vector2(radius * 0.1, 0), Vector2(radius * 0.2, radius)), Color("8b8063"))
		draw_circle(p - Vector2(0, radius * 0.3), radius, Color("91b292"))
		draw_circle(p - Vector2(radius * 0.45, radius * 0.6), radius * 0.6, Color("a9c49d"))

func _draw_prop(prop: Snapshot.PropData) -> void:
	var p := _map(prop.position)
	draw_set_transform(p, 0.0, Vector2.ONE * 0.8)
	match prop.kind:
		"bench", "seat", "seating":
			draw_rect(Rect2(-27, -9, 54, 15), Color("a48159"))
			draw_line(Vector2(-26, -14), Vector2(26, -14), Color("7d674c"), 5)
			draw_line(Vector2(-20, 5), Vector2(-20, 14), Color("7d674c"), 4)
			draw_line(Vector2(20, 5), Vector2(20, 14), Color("7d674c"), 4)
		"garden", "planter", "flowerbed":
			draw_style_box(Style.box(Color("b1c895"), 8, Color("9b855e"), 3), Rect2(-30, -16, 60, 32))
			for offset in [-18, 0, 18]:
				draw_circle(Vector2(offset, -2), 6, Color("ddab87"))
		"table":
			draw_circle(Vector2(0, 5), 26, Color("c8b991"))
			draw_circle(Vector2.ZERO, 26, Color("dfd0ab"))
		_:
			draw_style_box(Style.box(Color("c3ccbc"), 8, Color("9aac9b")), Rect2(-22, -20, 44, 40))
	draw_set_transform(Vector2.ZERO)
	_text(_label_position(p, 84, 36, -26), prop.name, 12, Style.MUTED, 84)

func _draw_supply(source: Dictionary) -> void:
	var p := _map(Vector2(float(source["x"]), float(source["y"])))
	draw_style_box(Style.box(Color("cebb92"), 4, Color("8c7955")), Rect2(p - Vector2(11, 10), Vector2(22, 20)))
	draw_line(p + Vector2(-8, -4), p + Vector2(8, -4), Color("8c7955"), 2)
	_text(_label_position(p, 84, 31, -18), str(source["name"]), 12, Style.MUTED, 84)

func _draw_delivery(delivery: Dictionary) -> void:
	var p := _map(Vector2(float(delivery["x"]), float(delivery["y"])))
	draw_rect(Rect2(p - Vector2(12, 8), Vector2(24, 16)), Color("748e9c"))
	draw_circle(p + Vector2(-8, 10), 4, Style.INK)
	draw_circle(p + Vector2(8, 10), 4, Style.INK)
	_text(p + Vector2(-35, -17), "配送途中", 11, Style.MUTED, 70)

func _draw_npc(npc: Snapshot.NPCData) -> void:
	var p := _map(npc.position)
	# Marker size and hit radius are screen pixels, independent of world extent.
	draw_set_transform(p, 0.0, Vector2.ONE * 0.8)
	draw_circle(Vector2(0, 15), 16, Color(0.3, 0.4, 0.27, 0.13))
	if npc.id == _selected_id:
		draw_arc(Vector2(0, 4), 26, 0, TAU, 32, Style.GREEN, 3)
	draw_style_box(Style.box(npc.color, 9, npc.color.darkened(0.15)), Rect2(-12, -3, 24, 25))
	draw_circle(Vector2(0, -13), 11, Color("e5bd97"))
	draw_arc(Vector2(0, -17), 10, PI, TAU, 16, Color("675a45"), 5)
	draw_circle(Vector2(-3, -13), 1, Style.INK)
	draw_circle(Vector2(3, -13), 1, Style.INK)
	draw_set_transform(Vector2.ZERO)
	var detailed: bool = npc.id == _selected_id or npc.id == _hovered_id
	var above: bool = p.y + (51 if detailed else 34) > size.y - 6
	if _snapshot.npcs.size() <= 8 or detailed:
		_text(_label_position(p, 84, -42 if above else 34, -42), npc.name, 14, Style.INK, 84)
	if detailed:
		_text(_label_position(p, 92, -25 if above else 51, -25), npc.activity.left(14), 11, Style.MUTED, 92)

func _label_position(at: Vector2, width: float, below: float, above: float) -> Vector2:
	var offset: float = above if at.y + below > size.y - 6 else below
	return Vector2(clamp(at.x - width / 2.0, 4.0, max(4.0, size.x - width - 4.0)), at.y + offset)

func _text(at: Vector2, value: String, font_size: int, color: Color, width: float = -1) -> void:
	draw_string(get_theme_default_font(), at, value, HORIZONTAL_ALIGNMENT_LEFT, width, font_size, color)

func _gui_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and _snapshot != null:
		_update_geometry()
		var hovered: String = ""
		for index in range(_snapshot.npcs.size() - 1, -1, -1):
			var npc: Snapshot.NPCData = _snapshot.npcs[index]
			if _map(npc.position).distance_to(event.position) <= NPC_HIT_RADIUS:
				hovered = npc.id
				break
		if _hovered_id != hovered:
			_hovered_id = hovered
			queue_redraw()
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT and event.pressed and _snapshot != null:
		_update_geometry()
		for index in range(_snapshot.npcs.size() - 1, -1, -1):
			var npc: Snapshot.NPCData = _snapshot.npcs[index]
			if _map(npc.position).distance_to(event.position) <= NPC_HIT_RADIUS:
				npc_selected.emit(npc.id)
				accept_event()
				return
