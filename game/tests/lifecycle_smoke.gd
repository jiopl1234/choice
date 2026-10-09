extends SceneTree
## Real client + HTTP authority + explicitly labeled external model fixtures.

var _app: Control
var _errors: PackedStringArray = []

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var scene := load("res://scenes/main.tscn") as PackedScene
	_app = scene.instantiate() as Control
	root.add_child(_app)
	await _wait("catalog_ready", true)
	_app.enter_catalog_event(0)
	await _wait("event_ready", true)
	var original: Dictionary = _app.get_ui_state()
	if not bool(original.get("event_ready", false)):
		_finish()
		return
	_check(str(original["connection_text"]).contains("固定模型替身"), "Fixture mode must be clearly visible")
	if OS.has_environment("CHOICE_EXPECTED_NPC_COUNT"):
		_check(int(original["npc_count"]) == int(OS.get_environment("CHOICE_EXPECTED_NPC_COUNT")), "The complete configured cast must participate in this lifecycle")
		_check(bool(original["all_npc_targets_visible"]), "The whole cast must have visible scene targets")
	var event_id: String = original["event_id"]
	_app.select_npc(original["first_npc_id"])
	_app.submit_intervention("请从庭院物资点给公共长椅送来一个休息座位，人物自行决定是否使用。")
	await _wait("admin_status", "completed", 30.0)
	if not _errors.is_empty():
		await _capture()
		_app.shutdown_session()
		await _wait("shutdown_saved", true)
		_finish()
		return
	var desired: String = OS.get_environment("CHOICE_UI_SCENARIO").trim_prefix("crowd-")
	await _wait("outcome", desired, 30.0)
	_check(int(_app.get_ui_state()["delivery_count"]) > 0, "Visible delivery must come from the authority")
	_check(_app.get_ui_state()["facility_text"] != original["facility_text"], "The displayed facility availability must change after the real delivery")
	_check(str(_app.get_ui_state()["dialogue_text"]) != "还没有新的对话。", "The authority must commit actual NPC dialogue")
	_check(str(_app.get_ui_state().get("world_log_text", "")).contains("送达"), "Public life records must show the actual delivery arrival")
	_app.set_information_mode(true)
	await _wait("full_ready", true)
	_check(str(_app.get_ui_state()["inspector_text"]).contains("记忆 · 含来源"), "Full view must expose explicit sourced memories")
	_check(int(_app.get_ui_state()["selected_memory_count"]) > 1, "The selected NPC must retain a newly experienced memory")
	_check(str(_app.get_ui_state()["reason_text"]).contains("私有评价标记"), "Full view must show the explicit private judge explanation")
	await _capture("-full")
	_app.set_information_mode(false)
	_check(int(_app.get_ui_state()["selected_memory_count"]) == 0, "Limited view must immediately hide private memories")
	_check(not str(_app.get_ui_state()["reason_text"]).contains("私有评价标记"), "Mode switch must immediately clear the private M explanation")
	_check(not str(_app.get_ui_state()["reason_tooltip"]).contains("私有评价标记"), "Private M tooltip must also clear synchronously")
	await _wait("limited_ready", true)
	_check(not str(_app.get_ui_state()["reason_text"]).contains("私有评价标记"), "Limited HTTP projection must not return the hidden explanation")
	if desired == "failure":
		_check(bool(_app.get_ui_state()["archive_read_only"]), "Failure must disable further interventions")
		_app.enter_catalog_event(0)
		await _wait("event_ready", true)
		_check(_app.get_ui_state()["event_id"] == event_id, "Archived candidate cannot be recreated")
		_check(bool(_app.get_ui_state()["archive_read_only"]), "Candidate reentry must remain read-only")
	else:
		_app.submit_intervention("请再从物资点送来一个座位，让大家自行安排。")
		await _wait("admin_status", "completed", 30.0)
		_check(_app.get_ui_state()["outcome"] == "success", "Success must remain while later interventions continue")
		_app.submit_intervention("请再准备一次长椅配送。")
		await _wait("admin_status", "executing", 15.0)
		_app.cancel_intervention()
		await _wait("admin_status", "cancelled", 10.0)
		_check(_app.get_ui_state()["outcome"] == "success", "Cancelling an unfinished delivery must preserve success")
		if OS.get_environment("CHOICE_UI_SCENARIO").begins_with("crowd-"):
			_app.enter_catalog_event(1)
			await _wait("event_ready", true)
			_check(_app.get_ui_state()["event_id"] != event_id, "The successful crowd event can be left for another independent event")
			await create_timer(0.5).timeout
			_app.enter_saved_event(event_id)
			await _wait("event_ready", true)
			_check(_app.get_ui_state()["outcome"] == "success" and int(_app.get_ui_state()["npc_count"]) == 20, "Revisit preserves success and the complete original cast")
	_app.reconnect_service()
	await _wait("event_ready", true)
	_check(_app.get_ui_state()["event_id"] == event_id, "Reconnect must preserve event identity")
	_check(_app.get_ui_state()["outcome"] == desired, "Reconnect must preserve the committed outcome")
	await process_frame
	await process_frame
	_check(bool(_app.get_ui_state()["layout_fits"]), "Lifecycle controls must fit the viewport")
	await _capture()
	_app.shutdown_session()
	await _wait("shutdown_saved", true)
	_finish()

func _wait(key: String, expected: Variant, seconds: float = 12.0) -> void:
	var deadline: int = Time.get_ticks_msec() + int(seconds * 1000)
	while Time.get_ticks_msec() < deadline:
		if _app.get_ui_state().get(key) == expected:
			return
		await process_frame
	_check(false, "Timed out for %s=%s; UI=%s" % [key, str(expected), str(_app.get_ui_state())])

func _capture(suffix: String = "") -> void:
	if not OS.has_environment("CHOICE_CAPTURE_PATH"):
		return
	if DisplayServer.get_name() == "headless":
		_check(false, "An actual display is required for capture")
		return
	var path: String = OS.get_environment("CHOICE_CAPTURE_PATH")
	if not suffix.is_empty():
		path = path.get_basename() + suffix + ".png"
	DirAccess.make_dir_recursive_absolute(path.get_base_dir())
	await RenderingServer.frame_post_draw
	_check(root.get_texture().get_image().save_png(path) == OK, "The actual viewport must save")
	print("UI_CAPTURE: " + path)

func _check(passed: bool, message: String) -> void:
	if not passed:
		_errors.append(message)
		push_error(message)

func _finish() -> void:
	if _errors.is_empty():
		print("UI_SMOKE_PASS: fixture lifecycle, dialogue, causal delivery, private views, outcome, reconnect, save")
	quit(0 if _errors.is_empty() else 1)
