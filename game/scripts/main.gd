extends Control
## Application entry. Public actions below are shared by controls and UI smoke.
const Config = preload("res://scripts/client_config.gd")
const Transport = preload("res://scripts/transport.gd")
const Snapshot = preload("res://scripts/event_snapshot.gd")
const Browser = preload("res://scripts/event_browser.gd")
const Courtyard = preload("res://scripts/courtyard_view.gd")
const Inspector = preload("res://scripts/npc_inspector.gd")
const Style = preload("res://scripts/ui_style.gd")

var _transport: Transport
var _browser: Browser
var _courtyard: Courtyard
var _inspector: Inspector
var _connection_label: Label
var _title_label: Label
var _region_label: Label
var _description_label: Label
var _score_label: Label
var _time_label: Label
var _reason_label: Label
var _runtime_label: Label
var _preparation_label: Label
var _preparation_retry: Button
var _version_row: VBoxContainer
var _version_label: Label
var _version_button: Button
var _dialogue_label: RichTextLabel
var _world_log_label: RichTextLabel
var _social_label: RichTextLabel
var _life_label: RichTextLabel
var _score_sources_label: RichTextLabel
var _activity_selector: OptionButton
var _admin_label: RichTextLabel
var _admin_selector: OptionButton
var _admin_cancel: Button
var _admin_input: TextEdit
var _admin_button: Button
var _pause_button: Button
var _mode_button: CheckButton
var _quit_button: Button
var _meter: ProgressBar
var _timer: Timer
var _snapshot: Snapshot
var _catalogue: Array = []
var _selected_npc_id: String = ""
var _connected: bool = false
var _catalog_ready: bool = false
var _loading: bool = false
var _poll_inflight: bool = false
var _heartbeat_inflight: bool = false
var _full_mode: bool = false
var _view_ready: bool = false
var _session_paused: bool = false
var _pause_pending: bool = false
var _admin_pending: bool = false
var _admin_answered: bool = false
var _admin_status: String = ""
var _admin_request_id: String = ""
var _last_admin_text: String = ""
var _admin_retry: bool = false
var _cancel_pending: bool = false
var _cancel_request_id: String = ""
var _intervention_ids: Array[String] = []
var _shutdown_pending: bool = false
var _shutdown_saved: bool = false
var _quit_after_save: bool = false
var _generation: int = 0
var _selection_generation: int = 0
var _view_generation: int = 0
var _session_revision: int = 0
var _create_ids: Dictionary = {}
var _tick: int = 0
var _preparation_id: String = ""
var _preparation_template: String = ""
var _preparation_status: String = ""
var _preparation_inflight: bool = false
var _version_pending: bool = false
var _version_request_id: String = ""

func _ready() -> void:
	get_tree().auto_accept_quit = false
	theme = Style.build_theme()
	_build_ui()
	_transport = Transport.new()
	add_child(_transport)
	_transport.completed.connect(_on_completed)
	_transport.failed.connect(_on_failed)
	_timer = Timer.new()
	_timer.wait_time = 0.65
	_timer.timeout.connect(_on_tick)
	add_child(_timer)
	_timer.start()
	reconnect_service()

func _build_ui() -> void:
	var margin := MarginContainer.new()
	margin.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	for side in ["left", "right", "top", "bottom"]:
		margin.add_theme_constant_override("margin_" + side, 20)
	add_child(margin)
	var column := VBoxContainer.new()
	margin.add_child(column)
	var header := HBoxContainer.new()
	column.add_child(header)
	var brand := Style.label("庭院  /  日常之间", 27)
	brand.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(brand)
	_mode_button = CheckButton.new()
	_mode_button.text = "有限观察"
	_mode_button.tooltip_text = "查看游戏明确记录的心理信息；查看不会改变人物知识。"
	_mode_button.toggled.connect(set_information_mode)
	header.add_child(_mode_button)
	_pause_button = Button.new()
	_pause_button.text = "暂停全部事件"
	_pause_button.disabled = true
	_pause_button.pressed.connect(func() -> void: pause_session(not _session_paused))
	header.add_child(_pause_button)
	var reconnect := Button.new()
	reconnect.text = "重新连接"
	reconnect.pressed.connect(reconnect_service)
	header.add_child(reconnect)
	_quit_button = Button.new()
	_quit_button.text = "保存并退出"
	_quit_button.pressed.connect(func() -> void: shutdown_session(true))
	header.add_child(_quit_button)
	_connection_label = Style.label("连接本地世界…", 14, true)
	column.add_child(_connection_label)
	var preparation_row := HBoxContainer.new()
	column.add_child(preparation_row)
	_preparation_label = Style.label("", 14)
	_preparation_label.max_lines_visible = 2
	_preparation_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_preparation_label.visible = false
	preparation_row.add_child(_preparation_label)
	_preparation_retry = Button.new()
	_preparation_retry.text = "重新准备这个候选"
	_preparation_retry.visible = false
	_preparation_retry.pressed.connect(retry_preparation)
	preparation_row.add_child(_preparation_retry)
	_version_row = VBoxContainer.new()
	_version_row.visible = false
	_version_label = Style.label("", 14, true)
	_version_label.max_lines_visible = 3
	_version_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_version_row.add_child(_version_label)
	_version_button = Button.new()
	_version_button.text = "采用当前模型继续"
	_version_button.tooltip_text = "记录新的模型选择，仅影响今后推进；已发生的经历与结局保留原记录。"
	_version_button.pressed.connect(continue_with_current_models)
	_version_row.add_child(_version_button)
	var body := HBoxContainer.new()
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	column.add_child(body)
	_browser = Browser.new()
	_browser.template_selected.connect(enter_catalog_event)
	_browser.event_selected.connect(enter_saved_event)
	body.add_child(Style.panel(_browser))
	var center := VBoxContainer.new()
	center.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body.add_child(center)
	_title_label = Style.label("留一点时间，看看生活", 25)
	_title_label.max_lines_visible = 2
	center.add_child(_title_label)
	_region_label = Style.label("选择事件后查看所在区域", 14, true)
	_region_label.max_lines_visible = 1
	center.add_child(_region_label)
	_description_label = Style.label("进入日常事件后，这里会显示当前人物、共同设施与发生的对话。", 15, true)
	_description_label.max_lines_visible = 3
	center.add_child(_description_label)
	var metrics := VBoxContainer.new()
	metrics.add_theme_constant_override("separation", 8)
	var metrics_row := HBoxContainer.new()
	metrics.add_child(metrics_row)
	_score_label = Style.label("M —  ·  入场后显示锁定阈值", 18)
	_score_label.max_lines_visible = 2
	_score_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	metrics_row.add_child(_score_label)
	_time_label = Style.label("模拟时间 —", 14, true)
	_time_label.autowrap_mode = TextServer.AUTOWRAP_OFF
	_time_label.custom_minimum_size.x = 175
	_time_label.size_flags_horizontal = Control.SIZE_SHRINK_END
	_time_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	metrics_row.add_child(_time_label)
	_meter = ProgressBar.new()
	_meter.show_percentage = false
	_meter.custom_minimum_size.y = 10
	metrics.add_child(_meter)
	_reason_label = Style.label("M 由 AI 根据事件证据评估。", 14, true)
	_reason_label.max_lines_visible = 3
	metrics.add_child(_reason_label)
	_runtime_label = Style.label("", 13, true)
	_runtime_label.max_lines_visible = 2
	metrics.add_child(_runtime_label)
	center.add_child(Style.panel(metrics))
	_courtyard = Courtyard.new()
	_courtyard.npc_selected.connect(select_npc)
	var world_panel := Style.panel(_courtyard)
	world_panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	center.add_child(world_panel)
	var conversations := VBoxContainer.new()
	_activity_selector = OptionButton.new()
	_activity_selector.add_item("眼前的声音")
	_activity_selector.add_item("生活记录")
	_activity_selector.add_item("社会往来")
	_activity_selector.add_item("环境与生活")
	_activity_selector.add_item("评分依据")
	_activity_selector.item_selected.connect(set_activity_page)
	conversations.add_child(_activity_selector)
	_dialogue_label = RichTextLabel.new()
	_dialogue_label.bbcode_enabled = false
	_dialogue_label.text = "还没有新的对话。"
	_dialogue_label.add_theme_font_size_override("normal_font_size", 14)
	_dialogue_label.add_theme_color_override("default_color", Style.MUTED)
	_dialogue_label.custom_minimum_size.y = 76
	conversations.add_child(_dialogue_label)
	_world_log_label = RichTextLabel.new()
	_world_log_label.bbcode_enabled = false
	_world_log_label.text = "还没有新的公开经历。"
	_world_log_label.add_theme_font_size_override("normal_font_size", 14)
	_world_log_label.add_theme_color_override("default_color", Style.MUTED)
	_world_log_label.custom_minimum_size.y = 76
	_world_log_label.visible = false
	conversations.add_child(_world_log_label)
	_social_label = _activity_label("尚无公开邀请、协商或共同规则。")
	conversations.add_child(_social_label)
	_life_label = _activity_label("尚无公开的环境变化或休息过程。")
	conversations.add_child(_life_label)
	_score_sources_label = _activity_label("切换到完整信息后，可查看评分时的原始依据。")
	_score_sources_label.selection_enabled = true
	conversations.add_child(_score_sources_label)
	center.add_child(Style.panel(conversations))
	var admin := VBoxContainer.new()
	admin.add_child(Style.label("向管理员表达一个意图", 17))
	var input_row := HBoxContainer.new()
	admin.add_child(input_row)
	_admin_input = TextEdit.new()
	_admin_input.placeholder_text = "例如：送来长椅，\n供邻居自行使用。"
	_admin_input.custom_minimum_size.y = 66
	_admin_input.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_admin_input.wrap_mode = TextEdit.LINE_WRAPPING_BOUNDARY
	input_row.add_child(_admin_input)
	_admin_button = Button.new()
	_admin_button.text = "提交意图"
	_admin_button.disabled = true
	_admin_button.pressed.connect(func() -> void: submit_intervention(_admin_input.text))
	input_row.add_child(_admin_button)
	_admin_selector = OptionButton.new()
	_admin_selector.clip_text = true
	_admin_selector.fit_to_longest_item = false
	_admin_selector.visible = false
	_admin_selector.item_selected.connect(func(index: int) -> void:
		if index < _intervention_ids.size():
			select_intervention(_intervention_ids[index])
	)
	admin.add_child(_admin_selector)
	_admin_label = RichTextLabel.new()
	_admin_label.bbcode_enabled = false
	_admin_label.custom_minimum_size.y = 80
	_admin_label.add_theme_font_size_override("normal_font_size", 14)
	_admin_label.add_theme_color_override("default_color", Style.MUTED)
	_admin_label.text = "进入事件后可提交；管理员会说明可用能力与真实执行状态。"
	admin.add_child(_admin_label)
	_admin_cancel = Button.new()
	_admin_cancel.text = "取消尚未发生的步骤"
	_admin_cancel.disabled = true
	_admin_cancel.pressed.connect(cancel_intervention)
	admin.add_child(_admin_cancel)
	var right := VBoxContainer.new()
	right.custom_minimum_size.x = 313
	body.add_child(right)
	right.add_child(_version_row)
	_inspector = Inspector.new()
	_inspector.npc_selected.connect(select_npc)
	var inspector_panel := Style.panel(_inspector)
	inspector_panel.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right.add_child(inspector_panel)
	right.add_child(Style.panel(admin))

func _activity_label(placeholder: String) -> RichTextLabel:
	var label := RichTextLabel.new()
	label.bbcode_enabled = false
	label.text = placeholder
	label.add_theme_font_size_override("normal_font_size", 14)
	label.add_theme_color_override("default_color", Style.MUTED)
	label.custom_minimum_size.y = 76
	label.visible = false
	return label

func reconnect_service() -> void:
	if _shutdown_pending:
		return
	_generation += 1
	_session_revision = 0
	_connected = false
	_catalog_ready = false
	_poll_inflight = false
	_heartbeat_inflight = false
	_loading = false
	_preparation_inflight = false
	_pause_pending = false
	_version_pending = false
	_admin_pending = false
	_cancel_pending = false
	_view_ready = false
	_clear_private_view()
	if not _admin_request_id.is_empty() and not _admin_answered:
		_admin_retry = true
		_admin_label.text = "上次请求尚未确认，可重新提交同一意图；不会创建第二个请求。"
	var config := Config.new()
	config.load_settings()
	_transport.configure(config.endpoint, config.token)
	_update_controls()
	if not config.error.is_empty():
		_connection_label.text = config.error
		return
	_connection_label.text = "正在连接本地世界…"
	_send("health", "/health")

func enter_catalog_event(index: int) -> void:
	if not _connected or _loading or index < 0 or index >= _catalogue.size():
		return
	var template_id: String = _catalogue[index]["template_id"]
	# Choosing another candidate is a new intent, not a retry of an old receipt.
	for unresolved_template in _create_ids.keys():
		if unresolved_template != template_id:
			_create_ids.erase(unresolved_template)
	_prepare_selection()
	if not _create_ids.has(template_id):
		_create_ids[template_id] = _request_id()
	_preparation_template = template_id
	_preparation_id = _create_ids[template_id]
	_send("create", "/v1/events", HTTPClient.METHOD_POST, {"template_id": template_id, "request_id": _create_ids[template_id]}, {"template_id": template_id})

func enter_saved_event(event_id: String) -> void:
	if not _connected or _loading or event_id.is_empty():
		return
	_create_ids.clear()
	_prepare_selection()
	_send("focus", "/v1/focus", HTTPClient.METHOD_POST, {"event_id": event_id, "request_id": _request_id()}, {"event_id": event_id})

func _prepare_selection() -> void:
	_selection_generation += 1
	_version_pending = false
	_version_request_id = ""
	_version_row.visible = false
	_preparation_status = ""
	_preparation_id = ""
	_preparation_template = ""
	_preparation_inflight = false
	_preparation_label.visible = false
	_preparation_retry.visible = false
	_loading = true
	_view_ready = false
	_selected_npc_id = ""
	_inspector.clear("正在进入事件…")
	_inspector.set_people([], "")
	_reason_label.text = "正在读取事件的评价。"
	_reason_label.tooltip_text = ""
	_score_sources_label.text = "正在读取本次事件的评分依据。"
	_admin_label.text = "正在读取本次事件。"
	_admin_status = ""
	_admin_answered = false
	_admin_request_id = ""
	_admin_retry = false
	_cancel_pending = false
	_cancel_request_id = ""
	_admin_selector.visible = false
	_intervention_ids.clear()
	_social_label.text = "正在读取本次事件的社会往来。"
	_life_label.text = "正在读取本次事件的环境与生活。"
	_update_controls()

func retry_preparation() -> void:
	if not _preparation_status in ["failed", "cancelled"] or not _connected or _loading:
		return
	for index in _catalogue.size():
		if _catalogue[index]["template_id"] == _preparation_template:
			enter_catalog_event(index)
			return

func _preparation_active() -> bool:
	return _preparation_status in ["queued", "generating", "validating", "evaluating"]

func _fetch_preparation() -> void:
	if not _connected or _shutdown_pending or _preparation_inflight or not _preparation_active():
		return
	_preparation_inflight = true
	_send("preparation", "/v1/preparations/%s" % _preparation_id.uri_encode(), HTTPClient.METHOD_GET, {}, {"template_id": _preparation_template, "request_id": _preparation_id})

func _accept_preparation(context: Dictionary, body: Dictionary) -> void:
	if body.get("request_id") != _preparation_id or body.get("template_id") != _preparation_template or not body.get("message") is String or not body.get("status") in ["queued", "generating", "validating", "evaluating", "ready", "failed", "cancelled"]:
		_on_failed("preparation", context, "事件准备响应格式无效；尚未确认新事件。")
		return
	var status: String = body["status"]
	if status == "ready" and (not body.get("event_id") is String or str(body["event_id"]).is_empty()):
		_on_failed("preparation", context, "准备完成但缺少事件身份；尚未进入事件。")
		return
	_preparation_status = status
	_preparation_label.text = "事件准备 · " + body["message"]
	_preparation_label.tooltip_text = _preparation_label.text
	_preparation_label.visible = status != "ready"
	_loading = _preparation_active() or status == "ready"
	if status == "ready":
		_create_ids.erase(_preparation_template)
		_send("focus", "/v1/focus", HTTPClient.METHOD_POST, {"event_id": body["event_id"], "request_id": _request_id()}, {"event_id": body["event_id"]})
	elif status in ["failed", "cancelled"]:
		# Failure happened before entry. A deliberate retry gets a new receipt;
		# uncertain HTTP retries keep their existing id instead.
		_create_ids.erase(_preparation_template)
		_inspector.clear("候选尚未进入挑战。可重新准备，或选择另一个事件。")
		_fetch_snapshot()
	_update_controls()

func select_npc(npc_id: String) -> void:
	if _snapshot == null or _loading:
		return
	_selected_npc_id = npc_id
	_courtyard.select_npc(npc_id)
	_inspector.show_npc(_snapshot.find_npc(npc_id), _full_mode and _view_ready and _snapshot.full_view, _npc_names())

func set_activity_view(world_records: bool) -> void:
	set_activity_page(1 if world_records else 0)

func set_activity_page(index: int) -> void:
	if index < 0 or index > 4:
		return
	_activity_selector.select(index)
	_dialogue_label.visible = index == 0
	_world_log_label.visible = index == 1
	_social_label.visible = index == 2
	_life_label.visible = index == 3
	_score_sources_label.visible = index == 4

func set_information_mode(full: bool) -> void:
	_full_mode = full
	_mode_button.set_pressed_no_signal(full)
	_mode_button.text = "完整信息" if full else "有限观察"
	_view_generation += 1
	_view_ready = false
	# Removing private text is synchronous; old full responses fail the view guard.
	_clear_private_view()
	_fetch_snapshot()

func _clear_private_view() -> void:
	_score_sources_label.text = "切换到完整信息后，可查看评分时的原始依据。"
	if _snapshot == null:
		return
	_inspector.show_npc(_snapshot.find_npc(_selected_npc_id), false, _npc_names())
	# Full M explanations can include explicit private motives. Clear them in the
	# same synchronous transition as NPC fields, including their tooltip.
	_reason_label.text = "正在读取当前信息范围内的评价。"
	_reason_label.tooltip_text = ""

func pause_session(paused: bool) -> void:
	if not _connected or _pause_pending or (_loading and not _preparation_active()) or _shutdown_pending:
		return
	_pause_pending = true
	# Reject snapshots already in flight before the control acknowledgement.
	_view_generation += 1
	_update_controls()
	_send("pause", "/v1/session/pause", HTTPClient.METHOD_POST, {"paused": paused, "request_id": _request_id()})

func continue_with_current_models() -> void:
	if _snapshot == null or not _connected or _loading or _version_pending or _shutdown_pending or _snapshot.outcome == "failure":
		return
	if _snapshot.archive_versioning.get("continuation_status") != "decision_required":
		return
	if _version_request_id.is_empty():
		_version_request_id = _request_id()
	_version_pending = true
	_view_generation += 1
	_update_controls()
	_send("version_policy", "/v1/events/%s/version-policy" % _snapshot.event_id.uri_encode(), HTTPClient.METHOD_POST, {"request_id": _version_request_id, "decision": "use_current_models"}, {"event_id": _snapshot.event_id})

func _version_locked() -> bool:
	return _snapshot != null and _snapshot.archive_versioning.get("continuation_status", "ready") in ["decision_required", "missing_dependencies"]

func submit_intervention(text: String) -> void:
	if _snapshot == null or not _connected or _loading or _admin_pending or _cancel_pending or _shutdown_pending or _snapshot.outcome == "failure" or _version_locked():
		return
	text = text.strip_edges()
	if text.is_empty() or text.length() > 4000:
		_admin_label.text = "请输入 1–4000 字的意图。"
		return
	if not _admin_retry or text != _last_admin_text:
		_admin_request_id = _request_id()
	_last_admin_text = text
	_admin_retry = false
	_admin_pending = true
	_admin_answered = false
	_admin_status = "pending"
	_cancel_request_id = ""
	_admin_label.text = "请求已发出，正在等待管理员确认…"
	_update_controls()
	_send("admin", "/v1/events/%s/interventions" % _snapshot.event_id.uri_encode(), HTTPClient.METHOD_POST, {"text": text, "request_id": _admin_request_id}, {"event_id": _snapshot.event_id, "admin_id": _admin_request_id})

func select_intervention(request_id: String) -> void:
	if _snapshot == null or _loading or _admin_pending or _cancel_pending:
		return
	for row in _snapshot.interventions:
		if row["request_id"] == request_id:
			_admin_request_id = request_id
			_cancel_request_id = ""
			_render_admin()
			_update_controls()
			return

func cancel_intervention() -> void:
	if _snapshot == null or not _connected or _loading or _cancel_pending or _admin_pending or _shutdown_pending or _version_locked() or not _can_cancel_selected():
		return
	if _cancel_request_id.is_empty():
		_cancel_request_id = _request_id()
	_cancel_pending = true
	_update_controls()
	_send("admin_cancel", "/v1/events/%s/interventions/%s/cancel" % [_snapshot.event_id.uri_encode(), _admin_request_id.uri_encode()], HTTPClient.METHOD_POST, {"request_id": _cancel_request_id}, {"event_id": _snapshot.event_id, "admin_id": _admin_request_id})

func shutdown_session(quit_after_save: bool = false) -> void:
	if _shutdown_pending:
		return
	_quit_after_save = quit_after_save
	if not _connected:
		# If a session was active, preserve the explicit failed-save state for retry.
		if _snapshot != null:
			_connection_label.text = "连接已中断，尚未确认保存。请重新连接后保存并退出。"
			return
		if quit_after_save:
			get_tree().quit()
		return
	_shutdown_pending = true
	_shutdown_saved = false
	# A close starts a new request generation; responses from the old scene session
	# must not repaint it after the backend has committed the saved state.
	_generation += 1
	_transport.cancel_all()
	_poll_inflight = false
	_heartbeat_inflight = false
	_pause_pending = false
	_admin_pending = false
	_cancel_pending = false
	_timer.stop()
	_version_pending = false
	_update_controls()
	_connection_label.text = "正在暂停全部事件并保存…"
	_send("shutdown", "/v1/session/shutdown", HTTPClient.METHOD_POST)

func get_ui_state() -> Dictionary:
	var rendered: Dictionary = _courtyard.render_observation()
	var visible_memory_count: int = 0
	if _full_mode and _view_ready and _snapshot != null:
		for npc in _snapshot.npcs:
			if npc.id == _selected_npc_id:
				visible_memory_count = npc.memories.size()
	return {
		"connected": _connected, "catalog_ready": _catalog_ready,
		"event_ready": _snapshot != null and not _loading and _view_ready,
		"event_id": _snapshot.event_id if _snapshot != null else "",
		"focus_event_id": _snapshot.focus_event_id if _snapshot != null else "",
		"catalogue_count": _catalogue.size(),
		"title_text": _title_label.text,
		"preparation_status": _preparation_status, "preparation_active": _preparation_active(),
		"preparation_text": _preparation_label.text,
		"can_retry_preparation": _preparation_retry.visible and not _preparation_retry.disabled,
		"region_text": _region_label.text if _snapshot != null else "",
		"world_width": _snapshot.width if _snapshot != null else 0,
		"world_height": _snapshot.height if _snapshot != null else 0,
		"visible_npc_count": rendered["visible_npc_count"],
		"all_npc_targets_visible": rendered["all_npc_targets_visible"],
		"npc_targets": rendered["npc_targets"],
		"facility_text": rendered["facility_text"],
		"traffic_text": rendered["traffic_text"],
		"weather_text": rendered["weather_text"],
		"selected_npc_id": _selected_npc_id,
		"selected_memory_count": visible_memory_count,
		"npc_count": _snapshot.npcs.size() if _snapshot != null else 0,
		"first_npc_id": _snapshot.npcs[0].id if _snapshot != null and not _snapshot.npcs.is_empty() else "",
		"simulation_time_ms": _snapshot.simulation_time_ms if _snapshot != null else 0,
		"paused": _session_paused and not _pause_pending and _snapshot != null and _snapshot.paused,
		"running": not _session_paused and not _pause_pending and _snapshot != null and not _snapshot.paused,
		"full_ready": _full_mode and _view_ready,
		"limited_ready": not _full_mode and _view_ready,
		"score_text": _score_label.text, "inspector_text": _inspector.display_text(),
		"reason_text": _reason_label.text, "reason_tooltip": _reason_label.tooltip_text,
		"score_sources_text": _score_sources_label.text, "score_sources_visible": _score_sources_label.visible,
		"runtime_text": _runtime_label.text,
		"version_text": _version_label.text if _version_row.visible else "",
		"can_accept_version": _version_row.visible and _version_button.visible and not _version_button.disabled,
		"continuation_status": _snapshot.archive_versioning.get("continuation_status", "") if _snapshot != null else "",
		"version_policy_revision": int(_snapshot.archive_versioning.get("policy_revision", 0)) if _snapshot != null else 0,
		"dialogue_text": _dialogue_label.text,
		"world_log_text": _world_log_label.text, "world_log_visible": _world_log_label.visible,
		"social_text": _social_label.text, "social_visible": _social_label.visible,
		"life_text": _life_label.text, "life_visible": _life_label.visible,
		"outcome": _snapshot.outcome if _snapshot != null else "",
		"outcome_reason": _snapshot.outcome_reason if _snapshot != null else "",
		"archive_read_only": _snapshot != null and _snapshot.outcome == "failure" and _admin_button.disabled,
		"delivery_count": _snapshot.deliveries.size() if _snapshot != null else 0,
		"intervention_count": _snapshot.interventions.size() if _snapshot != null else 0,
		"layout_fits": _layout_fits(), "clock_one_line": _time_label.get_line_count() == 1,
		"admin_status": _admin_status, "admin_answered": _admin_answered,
		"admin_text": _admin_label.text, "can_cancel": not _admin_cancel.disabled,
		"shutdown_saved": _shutdown_saved, "connection_text": _connection_label.text
	}

func _send(kind: String, path: String, method: int = HTTPClient.METHOD_GET, payload: Dictionary = {}, extra: Dictionary = {}) -> void:
	var context: Dictionary = {"generation": _generation, "selection": _selection_generation, "view": _view_generation, "full": _full_mode}
	context.merge(extra, true)
	_transport.send(kind, path, method, payload, context)

func _fetch_snapshot() -> void:
	if _snapshot == null or not _connected or _loading or _poll_inflight or _shutdown_pending or _pause_pending:
		return
	_poll_inflight = true
	_send("snapshot", "/v1/events/%s/snapshot?view=%s" % [_snapshot.event_id.uri_encode(), "full" if _full_mode else "limited"], HTTPClient.METHOD_GET, {}, {"event_id": _snapshot.event_id})

func _on_tick() -> void:
	if not _connected or _shutdown_pending:
		return
	_tick += 1
	_fetch_snapshot()
	_fetch_preparation()
	if _tick % 3 == 0 and not _heartbeat_inflight:
		_heartbeat_inflight = true
		_send("heartbeat", "/v1/session/heartbeat", HTTPClient.METHOD_POST)
	if _tick % 8 == 0:
		_send("events", "/v1/events")

func _on_completed(kind: String, context: Dictionary, body: Dictionary) -> void:
	if int(context["generation"]) != _generation:
		return
	if kind == "snapshot":
		_poll_inflight = false
	if kind == "heartbeat":
		_heartbeat_inflight = false
	if kind in ["create", "focus", "snapshot", "admin", "admin_cancel", "preparation", "version_policy"] and int(context["selection"]) != _selection_generation:
		return
	if kind == "version_policy":
		_version_pending = false
		_update_controls()
	if kind == "preparation":
		_preparation_inflight = false
	match kind:
		"health":
			if body.get("status") != "ok" or body.get("protocol_version") != 1 or not body.get("ai_mode") in ["unconfigured", "live", "fixture"]:
				_on_failed(kind, context, "服务协议不兼容，请使用与客户端配套的本地服务。")
				return
			_connected = true
			_connection_label.text = "本地世界已连接 · %s" % {"unconfigured": "模型尚未配置，人物等待 AI", "live": "真实模型", "fixture": "开发验证模式 · 固定模型替身"}[body["ai_mode"]]
			_send("catalog", "/v1/catalog")
			_send("events", "/v1/events")
			if _preparation_active():
				_loading = true
				_fetch_preparation()
			_fetch_snapshot()
		"catalog":
			if not _valid_list(body, ["template_id", "title", "description"], true):
				_on_failed(kind, context, "事件目录格式不兼容。")
				return
			_catalogue = body["events"]
			_catalog_ready = true
			_browser.set_catalogue(_catalogue)
		"events":
			if not _valid_list(body, ["event_id", "title"], false):
				_on_failed(kind, context, "已保存事件列表格式不兼容。")
				return
			_browser.set_saved(body["events"])
		"preparation":
			_accept_preparation(context, body)
		"create", "focus", "snapshot", "version_policy":
			if kind == "create" and body.has("request_id") and body.has("status"):
				_accept_preparation(context, body)
				return
			if kind == "snapshot" and int(context["view"]) != _view_generation:
				_fetch_snapshot()
				return
			var requested_full: bool = bool(context["full"]) if kind == "snapshot" else false
			var parsed: Dictionary = Snapshot.parse(body, requested_full)
			if not parsed["ok"]:
				_on_failed(kind, context, parsed["error"])
				return
			var next: Snapshot = parsed["snapshot"]
			if context.has("event_id") and next.event_id != context["event_id"]:
				_on_failed(kind, context, "快照的事件身份不匹配，当前事件未被覆盖。")
				return
			if next.session_revision < _session_revision:
				# Even a later HTTP completion can describe an older session transition.
				return
			if not next.focus_event_id.is_empty() and next.focus_event_id != next.event_id:
				_on_failed(kind, context, "聚焦事件已发生变化，请重新进入需要观察的事件。")
				return
			if kind in ["snapshot", "version_policy"] and _snapshot != null and (next.epoch < _snapshot.epoch or (next.epoch == _snapshot.epoch and next.revision < _snapshot.revision)):
				return
			if kind == "version_policy":
				_version_request_id = ""
			if kind != "snapshot":
				_loading = false
				if kind == "create":
					# Only uncertain retries retain an id. A new confirmed entry must
					# reach the authority again so its candidate binding also focuses it.
					_create_ids.erase(context["template_id"])
				_send("events", "/v1/events")
			_snapshot = next
			_session_revision = next.session_revision
			_view_ready = requested_full == _full_mode
			_session_paused = next.paused
			_render_snapshot()
			if not _view_ready:
				_fetch_snapshot()
		"pause":
			_pause_pending = false
			if not body.get("paused") is bool:
				_on_failed(kind, context, "暂停请求未得到有效确认。")
				return
			_session_paused = body["paused"]
			_fetch_snapshot()
		"admin", "admin_cancel":
			if kind == "admin":
				_admin_pending = false
			else:
				_cancel_pending = false
			if body.get("request_id") != context["admin_id"] or not body.get("status") is String or not body.get("message") is String:
				_on_failed(kind, context, "管理员请求未得到有效确认。")
				return
			_admin_answered = true
			_admin_status = body["status"]
			_admin_retry = false
			_cancel_request_id = ""
			_admin_label.text = "%s：%s" % [_status_name(_admin_status), body["message"]]
			_fetch_snapshot()
		"shutdown":
			_shutdown_pending = false
			if body.get("saved") != true:
				_on_failed(kind, context, "服务尚未确认保存，请重试保存并退出。")
				return
			_shutdown_saved = true
			_connected = false
			_connection_label.text = "全部事件已保存并暂停。"
			if _quit_after_save:
				get_tree().quit()
	_update_controls()

func _on_failed(kind: String, context: Dictionary, message: String) -> void:
	if int(context["generation"]) != _generation:
		return
	if kind == "snapshot":
		_poll_inflight = false
		if int(context["selection"]) != _selection_generation:
			return
		if int(context["view"]) != _view_generation:
			_fetch_snapshot()
			return
	if kind in ["create", "focus", "snapshot", "admin", "admin_cancel", "preparation", "version_policy"] and int(context["selection"]) != _selection_generation:
		return
	if kind == "preparation":
		_preparation_inflight = false
	match kind:
		"version_policy":
			_version_pending = false
			_connection_label.text = message + " 版本选择尚未确认，可以重试。"
		"admin":
			_admin_pending = false
			_admin_retry = true
			_admin_status = "unconfirmed"
			_admin_label.text = message + " 可重新提交同一意图。"
		"admin_cancel":
			_cancel_pending = false
			_admin_label.text = message + " 取消尚未确认，可重试取消。"
		"pause":
			_pause_pending = false
			_connection_label.text = message
		"shutdown":
			_shutdown_pending = false
			_connection_label.text = message
			_timer.start()
		_:
			_poll_inflight = false
			_heartbeat_inflight = false
			_loading = false
			_connected = false
			_connection_label.text = message
			if _snapshot == null:
				_inspector.clear("事件还未载入。")
	_update_controls()

func _render_snapshot() -> void:
	_title_label.text = _snapshot.title
	_title_label.tooltip_text = _snapshot.title
	_region_label.text = "区域：" + _snapshot.region
	_region_label.tooltip_text = _snapshot.region
	_description_label.text = _snapshot.description
	_description_label.tooltip_text = _snapshot.description
	var result: String = {"challenge": "观察中", "success": "成功已锁定", "failure": "失败归档 · 只读"}[_snapshot.outcome]
	_score_label.text = "M %.1f  ·  成功 ≥ %.1f / 失败 ≤ %.1f  ·  %s" % [_snapshot.m_value, _snapshot.win_threshold, _snapshot.loss_threshold, result]
	_meter.value = _snapshot.m_value
	var seconds := int(_snapshot.simulation_time_ms / 1000)
	var clock_status: String = "已归档" if _snapshot.simulation_mode == "stopped" else ("已暂停" if _snapshot.paused else "模拟中")
	if _version_locked():
		clock_status = "等待继续"
	_time_label.text = "%02d:%02d:%02d · %s" % [int(seconds / 3600), int(seconds / 60) % 60, seconds % 60, clock_status]
	var ai_message: String = str(_snapshot.ai_status.get("message", ""))
	if not _snapshot.outcome_reason.is_empty():
		ai_message = _snapshot.outcome_reason
	var ai_mode: String = str(_snapshot.ai_status.get("mode", "unconfigured"))
	_reason_label.text = ("待评估 · 保留上次有效 M。 " if _snapshot.m_pending else "") + _snapshot.m_reason
	if ai_message != _snapshot.m_reason:
		_reason_label.text += "\n" + ai_message
	if ai_mode == "fixture":
		_reason_label.text += "\n开发验证模式：固定模型替身。"
	_reason_label.tooltip_text = _reason_label.text
	_score_sources_label.text = preload("res://scripts/score_explanation.gd").describe(_snapshot.m_explanation) if _full_mode and _view_ready and _snapshot.full_view else "切换到完整信息后，可查看评分时的原始依据。"
	var cadence: String = str(_snapshot.runtime.get("cadence", "success" if _snapshot.outcome == "success" else _snapshot.simulation_mode))
	var cadence_name: String = {"foreground": "前台生活", "background": "后台低频生活", "success": "成功后低频生活", "stopped": "已停止"}.get(cadence, cadence)
	_runtime_label.text = cadence_name
	if not _snapshot.runtime.is_empty():
		_runtime_label.text += " · " + str(_snapshot.runtime["message"])
		var lag_seconds: int = int(_snapshot.runtime["lag_ms"] / 1000)
		var unchanged_seconds: int = int(max(0, _snapshot.simulation_time_ms - int(_snapshot.runtime["last_semantic_update_ms"])) / 1000)
		_runtime_label.text += " · 模型等待 %d 秒 · 距上次生活变化 %d 秒" % [lag_seconds, unchanged_seconds]
	_runtime_label.tooltip_text = _runtime_label.text
	var versioning: Dictionary = _snapshot.archive_versioning
	var missing_dependencies: bool = false
	for dependency in versioning.get("dependencies", []):
		missing_dependencies = missing_dependencies or dependency.get("status") == "missing"
	_version_row.visible = _version_locked() or missing_dependencies or versioning.get("history_status") == "legacy_unknown"
	_version_label.text = str(versioning.get("message", ""))
	_version_label.tooltip_text = _version_label.text
	_courtyard.show_snapshot(_snapshot)
	_courtyard.select_npc(_selected_npc_id)
	_inspector.set_people(_snapshot.npcs, _selected_npc_id)
	_inspector.show_npc(_snapshot.find_npc(_selected_npc_id), _full_mode and _view_ready and _snapshot.full_view, _npc_names())
	var lines := PackedStringArray()
	for entry in _snapshot.dialogue.slice(max(0, _snapshot.dialogue.size() - 3)):
		if entry is Dictionary:
			lines.append("%s：%s" % [entry.get("speaker_name", entry.get("speaker", "人物")), entry.get("text", "")])
		elif entry is String:
			lines.append(entry)
	_dialogue_label.text = "\n".join(lines) if not lines.is_empty() else "还没有新的对话。"
	var public_records := PackedStringArray()
	for fact in _snapshot.facts:
		# This shared feed stays public even when the player inspects psychology.
		if fact.get("public", false) != true:
			continue
		var fact_seconds: int = int(fact["simulation_time_ms"] / 1000)
		public_records.append("%02d:%02d:%02d  %s" % [int(fact_seconds / 3600), int(fact_seconds / 60) % 60, fact_seconds % 60, fact["text"]])
	_world_log_label.text = "\n".join(public_records.slice(max(0, public_records.size() - 20))) if not public_records.is_empty() else "还没有新的公开经历。"
	var names: Dictionary = _npc_names()
	for prop in _snapshot.props:
		names[prop.id] = prop.name
	for source in _snapshot.supply_sources:
		names[source["id"]] = source["name"]
	_social_label.text = preload("res://scripts/social_snapshot.gd").describe(_snapshot.social, names, _snapshot.simulation_time_ms)
	_life_label.text = preload("res://scripts/life_snapshot.gd").describe(_snapshot.life, names, _snapshot.simulation_time_ms)
	_render_admin()

func _status_name(status: String) -> String:
	return {"unavailable": "暂不可用", "pending": "待处理", "queued": "排队中", "planning": "规划中", "executing": "执行中", "completed": "已完成", "rejected": "未执行", "cancelled": "已取消"}.get(status, status)

func _render_admin() -> void:
	_intervention_ids.clear()
	_admin_selector.clear()
	for row in _snapshot.interventions:
		_intervention_ids.append(row["request_id"])
		_admin_selector.add_item("%d · %s · %s" % [_intervention_ids.size(), _status_name(row["status"]), str(row["message"]).left(28)])
	_admin_selector.visible = _intervention_ids.size() > 1
	if _admin_request_id.is_empty() and not _intervention_ids.is_empty():
		_admin_request_id = _intervention_ids.back()
	var index: int = _intervention_ids.find(_admin_request_id)
	if index >= 0:
		_admin_selector.select(index)
		var row: Dictionary = _snapshot.interventions[index]
		_admin_status = row["status"]
		_admin_answered = true
		_admin_retry = false
		var progress: String = " · %d/%d 步" % [int(row["completed_steps"]), int(row["total_steps"])] if int(row["total_steps"]) > 0 else ""
		_admin_label.text = "%s%s：%s" % [_status_name(_admin_status), progress, row["message"]]
		for alternative in row.get("alternatives", []):
			_admin_label.text += "\n可尝试：" + str(alternative)
	elif _admin_status.is_empty():
		_admin_label.text = "事件已归档，不能再干预。" if _snapshot.outcome == "failure" else "管理员会按真实能力说明当前状态。"

func _update_controls() -> void:
	var can_act: bool = _connected and not _loading and not _shutdown_pending
	_browser.set_busy(not can_act)
	_pause_button.disabled = not _connected or _shutdown_pending or _pause_pending or (_loading and not _preparation_active())
	_pause_button.text = "等待确认…" if _pause_pending else ("继续全部事件" if _session_paused else "暂停全部事件")
	_admin_button.disabled = not can_act or _snapshot == null or _admin_pending or _cancel_pending or _version_locked() or (_snapshot != null and _snapshot.outcome == "failure")
	_admin_button.text = "等待确认…" if _admin_pending else ("重试同一意图" if _admin_retry else "提交意图")
	_admin_input.editable = can_act and _snapshot != null and _snapshot.outcome != "failure" and not _version_locked()
	_admin_cancel.disabled = not can_act or _cancel_pending or _admin_pending or _snapshot == null or _version_locked() or (_snapshot != null and _snapshot.outcome == "failure") or not _can_cancel_selected()
	_admin_cancel.text = "正在取消…" if _cancel_pending else "取消尚未发生的步骤"
	_admin_selector.disabled = not can_act or _admin_pending or _cancel_pending
	_quit_button.disabled = _shutdown_pending
	_quit_button.text = "正在保存…" if _shutdown_pending else "保存并退出"
	_preparation_retry.visible = _preparation_status in ["failed", "cancelled"]
	_preparation_retry.disabled = not can_act
	_version_button.visible = _snapshot != null and _snapshot.outcome != "failure" and _snapshot.archive_versioning.get("continuation_status") == "decision_required"
	_version_button.disabled = not can_act or _version_pending
	_version_button.text = "正在记录…" if _version_pending else "采用当前模型继续"

func _can_cancel_selected() -> bool:
	if _snapshot != null:
		for row in _snapshot.interventions:
			if row["request_id"] == _admin_request_id:
				return bool(row.get("can_cancel", row["status"] in ["queued", "planning", "executing"]))
	return _admin_status in ["queued", "planning", "executing"]

func _valid_list(body: Dictionary, fields: Array, catalogue: bool) -> bool:
	if not body.get("events") is Array or body["events"].size() > 1000:
		return false
	for row in body["events"]:
		if not row is Dictionary:
			return false
		for field in fields:
			if not row.get(field) is String:
				return false
		if catalogue:
			var count_value: Variant = row.get("npc_count")
			if (not count_value is float and not count_value is int) or not is_finite(float(count_value)) or float(count_value) != floor(float(count_value)) or float(count_value) < 1 or float(count_value) > 200:
				return false
	return true

func _request_id() -> String:
	return Crypto.new().generate_random_bytes(16).hex_encode()

func _npc_names() -> Dictionary:
	var names: Dictionary = {}
	if _snapshot != null:
		for npc in _snapshot.npcs:
			names[npc.id] = npc.name
		for prop in _snapshot.props:
			names[prop.id] = prop.name
		for source in _snapshot.supply_sources:
			names[source["id"]] = source["name"]
		for fact in _snapshot.facts:
			var seconds: int = int(fact["simulation_time_ms"] / 1000)
			names[fact["id"]] = "来源记录 %02d:%02d · %s" % [int(seconds / 60), seconds % 60, str(fact["text"]).left(80)]
	return names

func _layout_fits() -> bool:
	var visible_rect: Rect2 = get_viewport().get_visible_rect().grow(1.0)
	for control in [_courtyard, _admin_input, _admin_button, _admin_cancel, _pause_button, _quit_button, _time_label, _version_label, _version_button]:
		if control.is_visible_in_tree() and not visible_rect.encloses((control as Control).get_global_rect()):
			return false
	return true

func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_CLOSE_REQUEST:
		shutdown_session(true)
