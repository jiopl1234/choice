extends "res://tests/ui_smoke.gd"
## The same controls must expose a migrated event and retain its archived peer.

func _run() -> void:
	_app = load("res://scenes/main.tscn").instantiate() as Control
	root.add_child(_app)
	await _wait_for("catalog_ready", 12.0)
	var active_id := OS.get_environment("CHOICE_LEGACY_ACTIVE")
	var archived_id := OS.get_environment("CHOICE_LEGACY_ARCHIVED")
	_app.enter_saved_event(active_id)
	await _wait_for("event_ready", 12.0)
	var state: Dictionary = _app.get_ui_state()
	_check(bool(state.get("can_accept_version", false)), "Old unknown models must require a visible deliberate continuation choice")
	_check(not str(state.get("version_text", "")).is_empty(), "Migration must explain why continuation waits")
	if not _errors.is_empty():
		_finish()
		return
	_check(str(state["event_id"]) == active_id and int(state["npc_count"]) == 3, "Migration must retain the original cast and event")
	_check(str(state["score_text"]).contains("50.0"), "Reading must not resample the old M")
	await process_frame
	_check(bool(_app.get_ui_state()["layout_fits"]), "Version controls must fit beside ordinary game controls")
	await _capture_if_requested()
	var frozen_time: int = int(state["simulation_time_ms"])
	_app.pause_session(false)
	await _wait_for("running", 12.0)
	await create_timer(1.2).timeout
	_check(int(_app.get_ui_state()["simulation_time_ms"]) == frozen_time, "Ordinary resume must not silently change historical model policy")
	_app.pause_session(true)
	await _wait_for("paused", 12.0)
	_app.select_npc(str(state["first_npc_id"]))
	_app.set_information_mode(true)
	await _wait_for("full_ready", 12.0)
	_check(int(_app.get_ui_state()["selected_memory_count"]) > 0, "Old sourced memories must still be readable")
	var revision: int = int(_app.get_ui_state()["version_policy_revision"])
	_app.continue_with_current_models()
	_app.continue_with_current_models()
	var deadline := Time.get_ticks_msec() + 12000
	while Time.get_ticks_msec() < deadline and str(_app.get_ui_state().get("continuation_status", "")) != "ready":
		await process_frame
	_check(str(_app.get_ui_state().get("continuation_status", "")) == "ready", "Explicit continuation must reach the real version-policy endpoint")
	await _wait_for("full_ready", 12.0)
	_check(int(_app.get_ui_state()["version_policy_revision"]) == revision + 1, "A double click must record exactly one future model-policy choice")
	_check(bool(_app.get_ui_state()["paused"]), "Choosing models must preserve the global pause")
	_app.pause_session(false)
	await _wait_for("running", 12.0)
	await create_timer(1.2).timeout
	_check(int(_app.get_ui_state()["simulation_time_ms"]) > frozen_time, "The original event can continue after a deliberate version choice")
	_app.enter_saved_event(archived_id)
	await _wait_for("event_ready", 12.0)
	_check(bool(_app.get_ui_state()["archive_read_only"]), "The old failed event must remain entirely archived")
	_check(not bool(_app.get_ui_state()["can_accept_version"]), "A version update must never revive a failed event")
	_check(str(_app.get_ui_state()["score_text"]).contains("20.0"), "Ordinary failure must preserve the recorded M")
	_app.select_npc(str(_app.get_ui_state()["first_npc_id"]))
	_check(int(_app.get_ui_state()["selected_memory_count"]) > 0, "Old archived NPC memory must remain available")
	_app.set_information_mode(false)
	_check(not str(_app.get_ui_state()["inspector_text"]).contains("记忆 · 含来源"), "Migration must preserve immediate private-view clearing")
	await _wait_for("limited_ready", 12.0)
	_app.reconnect_service()
	await _wait_for("event_ready", 12.0)
	_check(str(_app.get_ui_state()["event_id"]) == archived_id and bool(_app.get_ui_state()["archive_read_only"]), "Reconnection must restore the same readonly archive")
	_app.shutdown_session()
	await _wait_for("shutdown_saved", 12.0)
	if _errors.is_empty():
		print("UI_VERSION_PASS")
	_finish()
