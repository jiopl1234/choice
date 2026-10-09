extends SceneTree
## Public scene smoke: use the same application actions as its controls.
## Run against the real local backend with CHOICE_SESSION_TOKEN configured.

var _app: Control
var _errors: PackedStringArray = []

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var scene := load("res://scenes/main.tscn") as PackedScene
	if scene == null:
		_fail("The public main scene must load")
		_finish()
		return
	_app = scene.instantiate() as Control
	root.add_child(_app)
	await _wait_for("catalog_ready", 12.0)
	_check(bool(_app.get_ui_state().get("catalog_ready", false)), "Catalogue must arrive from HTTP")
	if not _errors.is_empty():
		_finish()
		return
	_app.enter_catalog_event(0)
	await _wait_for("event_ready", 12.0)
	var state: Dictionary = _app.get_ui_state()
	_check(bool(state.get("event_ready", false)), "Enter must render an authoritative event")
	_check(int(state.get("npc_count", 0)) > 0, "Event must render NPCs")
	if OS.has_environment("CHOICE_EXPECTED_NPC_COUNT"):
		_check(int(state.get("npc_count", 0)) == int(OS.get_environment("CHOICE_EXPECTED_NPC_COUNT")), "All configured people must appear in the real client")
	_check(str(state.get("score_text", "")).contains("M"), "M and thresholds must be visible")
	if not _errors.is_empty():
		_finish()
		return
	var event_id: String = state["event_id"]
	await _check_region_rendering()
	if int(state.get("catalogue_count", 0)) > 1:
		_app.enter_catalog_event(1)
		await _wait_for("event_ready", 12.0)
		_check(str(_app.get_ui_state()["event_id"]) != event_id, "Second candidate must be independently instantiated")
		await _check_region_rendering()
		_app.enter_catalog_event(0)
		await _wait_for("event_ready", 12.0)
		_check(str(_app.get_ui_state()["event_id"]) == event_id, "A→B→A must return the original candidate-bound event")
		_check(str(_app.get_ui_state().get("focus_event_id", "")) == event_id, "Returning to A must actually focus A")
		if not _errors.is_empty():
			_finish()
			return
	_app.select_npc(str(state["first_npc_id"]))
	_check(str(_app.get_ui_state()["inspector_text"]).contains("可观察"), "NPC inspection must show observable data")
	await process_frame
	await process_frame
	_check(bool(_app.get_ui_state()["layout_fits"]), "Courtyard and administrator controls must fit the viewport")
	_check(bool(_app.get_ui_state()["clock_one_line"]), "Simulation clock must stay on one readable line")
	await _capture_if_requested()
	_app.set_information_mode(true)
	await _wait_for("full_ready", 12.0)
	_check(str(_app.get_ui_state()["inspector_text"]).contains("记忆 · 含来源"), "Full view must show explicit memory fields")
	_app.set_information_mode(false)
	# Private data must disappear synchronously, before the HTTP response.
	_check(not str(_app.get_ui_state()["inspector_text"]).contains("记忆 · 含来源"), "Limited view must immediately remove private fields")
	await _wait_for("limited_ready", 12.0)
	_check(str(_app.get_ui_state()["event_id"]) == event_id, "View switching must keep the same event")
	_app.pause_session(true)
	await _wait_for("paused", 12.0)
	_check(bool(_app.get_ui_state()["paused"]), "Pause must be acknowledged by service")
	var frozen_time: int = _app.get_ui_state()["simulation_time_ms"]
	await create_timer(1.2).timeout
	_check(int(_app.get_ui_state()["simulation_time_ms"]) == frozen_time, "Paused time must remain frozen")
	_app.pause_session(false)
	await _wait_for("running", 12.0)
	await create_timer(0.9).timeout
	_check(int(_app.get_ui_state()["simulation_time_ms"]) > frozen_time, "Resume must continue authoritative time")
	_app.pause_session(true)
	await _wait_for("paused", 12.0)
	_app.submit_intervention("让午休时想聊天和想安静的人都有地方坐")
	await _wait_for("admin_answered", 12.0)
	_check(str(_app.get_ui_state()["admin_status"]) != "", "Admin must have a real response")
	_app.reconnect_service()
	await _wait_for("connected", 12.0)
	await _wait_for("event_ready", 12.0)
	_check(str(_app.get_ui_state()["event_id"]) == event_id, "Reconnect must preserve current event identity")
	_app.shutdown_session()
	await _wait_for("shutdown_saved", 12.0)
	_check(bool(_app.get_ui_state()["shutdown_saved"]), "Graceful close must save through the backend")
	_finish()

func _wait_for(flag: String, seconds: float) -> void:
	var deadline := Time.get_ticks_msec() + int(seconds * 1000.0)
	while Time.get_ticks_msec() < deadline:
		if bool(_app.get_ui_state().get(flag, false)):
			return
		await process_frame
	_fail("Timed out waiting for %s; UI: %s" % [flag, _app.get_ui_state()])

func _check_region_rendering() -> void:
	await process_frame
	await process_frame
	var state: Dictionary = _app.get_ui_state()
	_check(not str(state.get("region_text", "")).is_empty(), "The authoritative region must be visibly displayed")
	_check(int(state.get("world_width", 0)) >= 1 and int(state.get("world_height", 0)) >= 1, "Scene dimensions must come from the snapshot")
	_check(bool(state.get("all_npc_targets_visible", false)), "All valid NPC positions must render reachable scene targets")
	_check(int(state.get("visible_npc_count", -1)) == int(state["npc_count"]), "Large and small regions must not crop valid NPCs")
	var targets: Array = state.get("npc_targets", [])
	if not targets.is_empty():
		# Exercise the public scene input path at the rendered marker, including in
		# boundary-sized worlds. Pick the topmost marker if positions overlap.
		var target: Dictionary = targets.back()
		var press := InputEventMouseButton.new()
		press.button_index = MOUSE_BUTTON_LEFT
		press.button_mask = MOUSE_BUTTON_MASK_LEFT
		press.pressed = true
		press.position = target["position"]
		press.global_position = target["position"]
		# In headless mode the display server does not dispatch globally parsed
		# mouse events to a Window. Feed the genuine event to the public viewport
		# input pipeline, with the rendered target already in viewport coordinates.
		root.push_input(press, true)
		await process_frame
		_check(str(_app.get_ui_state().get("selected_npc_id", "")) == str(target["id"]), "Rendered NPC marker must receive actual scene clicks")
		var release := InputEventMouseButton.new()
		release.button_index = MOUSE_BUTTON_LEFT
		release.position = target["position"]
		release.global_position = target["position"]
		root.push_input(release, true)

func _check(condition: bool, message: String) -> void:
	if not condition:
		_fail(message)

func _capture_if_requested() -> void:
	if not OS.has_environment("CHOICE_CAPTURE_PATH"):
		return
	if DisplayServer.get_name() == "headless":
		_fail("CHOICE_CAPTURE_PATH requires an actual rendering display")
		return
	var path: String = OS.get_environment("CHOICE_CAPTURE_PATH")
	var directory_error := DirAccess.make_dir_recursive_absolute(path.get_base_dir())
	if directory_error != OK:
		_fail("Cannot create capture directory")
		return
	await process_frame
	await process_frame
	await RenderingServer.frame_post_draw
	var capture_error := root.get_texture().get_image().save_png(path)
	_check(capture_error == OK, "Rendered viewport capture must save")
	if capture_error == OK:
		print("UI_CAPTURE: " + path)

func _fail(message: String) -> void:
	_errors.append(message)
	push_error(message)

func _finish() -> void:
	if _errors.is_empty():
		print("UI_SMOKE_PASS: entry, NPC inspection, information modes, pause/resume, admin response, reconnect, shutdown")
	quit(0 if _errors.is_empty() else 1)
