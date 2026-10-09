extends "res://tests/lifecycle_smoke.gd"
## Player actions and rendered conditions, backed by the production HTTP server.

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
	_app.set_activity_page(3)
	_check(bool(_app.get_ui_state()["life_visible"]), "Public life panel is selectable")
	_check(_app.get_ui_state()["weather_text"] == "晴天", "The initial weather is visible")
	_app.submit_intervention("让本地云层慢慢聚拢，形成普通多云天气。")
	await _wait("admin_status", "executing")
	_app.pause_session(true)
	await _wait("paused", true)
	var conditions: String = _app.get_ui_state()["life_text"]
	await create_timer(0.8).timeout
	_check(_app.get_ui_state()["life_text"] == conditions, "Pausing freezes the real weather transition")
	await _capture("-waiting")
	_app.pause_session(false)
	await _wait("running", true)
	await _wait("admin_status", "completed", 25.0)
	_check(_app.get_ui_state()["weather_text"] == "多云", "Clouds reach their actual configured endpoint")
	_app.submit_intervention("接着让这片本地云层逐渐带来小雨。")
	await _wait("admin_status", "executing")
	await _wait("admin_status", "completed", 25.0)
	_check(_app.get_ui_state()["weather_text"] == "小雨", "Rain arrives through a second physical transition")
	_check(str(_app.get_ui_state()["life_text"]).contains("可避雨处"), "Only configured shelters are displayed")
	_check(_app.get_ui_state()["outcome"] == "challenge", "Weather does not directly set success or failure")
	_app.reconnect_service()
	await _wait("event_ready", true)
	_check(_app.get_ui_state()["event_id"] == identity, "Weather reconnects to the same event")
	_check(_app.get_ui_state()["weather_text"] == "小雨", "Completed weather is preserved")
	_check(bool(_app.get_ui_state()["layout_fits"]), "The life panel fits the viewport")
	await _capture()
	_app.shutdown_session()
	await _wait("shutdown_saved", true)
	_finish()

func _finish() -> void:
	if _errors.is_empty():
		print("UI_SMOKE_PASS: gradual weather, pause, shelter, reconnect, save")
	quit(0 if _errors.is_empty() else 1)
