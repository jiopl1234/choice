extends "res://tests/lifecycle_smoke.gd"
## Drive the same player actions against the shared-passage authority.

func _run() -> void:
	_app = (load("res://scenes/main.tscn") as PackedScene).instantiate() as Control
	root.add_child(_app)
	await _wait("catalog_ready", true)
	_app.enter_catalog_event(0)
	await _wait("event_ready", true)
	if not bool(_app.get_ui_state().get("event_ready", false)):
		_finish()
		return
	var identity: String = _app.get_ui_state()["event_id"]
	_check(str(_app.get_ui_state()["connection_text"]).contains("固定模型替身"), "Fixture mode must stay visible")
	_app.submit_intervention("请从茶水站给右边休息处送一杯茶，按实际通路等候和送达。")
	await _wait("admin_status", "executing")
	var deadline: int = Time.get_ticks_msec() + 8000
	while Time.get_ticks_msec() < deadline and not str(_app.get_ui_state().get("traffic_text", "")).contains("入口等候 2"):
		await process_frame
	_check(str(_app.get_ui_state().get("traffic_text", "")).contains("入口等候 2"), "Both another NPC and the shipment must visibly wait for the same path")
	_check(not str(_app.get_ui_state()["world_log_text"]).contains("已送达"), "A queued shipment must not claim arrival")
	_app.pause_session(true)
	await _wait("paused", true)
	var frozen_time: int = int(_app.get_ui_state()["simulation_time_ms"])
	await create_timer(0.8).timeout
	_check(int(_app.get_ui_state()["simulation_time_ms"]) == frozen_time, "Pausing freezes queued movement")
	await _capture("-waiting")
	_app.pause_session(false)
	await _wait("running", true)
	await _wait("admin_status", "completed", 30.0)
	_check(str(_app.get_ui_state()["world_log_text"]).contains("送达"), "Delivery arrival must be a real visible fact")
	_check(str(_app.get_ui_state()["facility_text"]).contains("茶水 1 份"), "The same destination inventory supplies the visible cup")
	_check(_app.get_ui_state()["outcome"] == "challenge", "The physical process must not directly determine M")
	_app.reconnect_service()
	await _wait("event_ready", true)
	_check(_app.get_ui_state()["event_id"] == identity, "Reconnection keeps the same passage and event")
	_check(bool(_app.get_ui_state()["layout_fits"]), "All traffic controls fit the viewport")
	await _capture()
	_app.shutdown_session()
	await _wait("shutdown_saved", true)
	_finish()

func _finish() -> void:
	if _errors.is_empty():
		print("UI_SMOKE_PASS: shared passage, real delivery wait, pause, reconnect, save")
	quit(0 if _errors.is_empty() else 1)
