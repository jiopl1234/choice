extends "res://tests/lifecycle_smoke.gd"
## Actual recovery, delivered tools, one consumed water unit, and public growth.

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
	await _contains_life("正在休息", 10.0)
	_check(not str(_app.get_ui_state()["life_text"]).contains("正在浇水"), "Care cannot begin before supplies arrive")
	_app.select_npc(_app.get_ui_state()["first_npc_id"])
	_check(not str(_app.get_ui_state()["inspector_text"]).contains("生活需要"), "Limited mode does not expose private need values")
	_app.set_information_mode(true)
	await _wait("full_ready", true)
	_check(str(_app.get_ui_state()["inspector_text"]).contains("生活需要"), "Full mode displays explicitly recorded needs")
	_app.set_information_mode(false)
	_check(not str(_app.get_ui_state()["inspector_text"]).contains("生活需要"), "Leaving full mode clears need values synchronously")
	await _wait("limited_ready", true)
	_app.submit_intervention("请给共享花坛送一份水和一件浇水工具，是否照料由邻居自己决定。")
	await _wait("admin_status", "executing")
	await _wait("admin_status", "completed", 20.0)
	await _contains_life("正在浇水", 12.0)
	_app.pause_session(true)
	await _wait("paused", true)
	var frozen: String = _app.get_ui_state()["life_text"]
	await create_timer(0.8).timeout
	_check(_app.get_ui_state()["life_text"] == frozen, "Pause freezes the real rest and care processes")
	await _capture("-care")
	_app.pause_session(false)
	await _wait("running", true)
	await _contains_life("浇水完成", 15.0)
	await _contains_life("休息完成", 15.0)
	_check(str(_app.get_ui_state()["facility_text"]).contains("水 0 份"), "One actual water unit is consumed exactly once")
	_check(str(_app.get_ui_state()["facility_text"]).contains("浇水工具 1 件"), "The watering tool remains reusable")
	_check(_app.get_ui_state()["outcome"] == "challenge", "Care does not directly set M or the outcome")
	_app.reconnect_service()
	await _wait("event_ready", true)
	_check(_app.get_ui_state()["event_id"] == identity, "Recovery preserves the same plant and people")
	_check(str(_app.get_ui_state()["life_text"]).contains("浇水完成"), "Care history survives reconnect")
	_check(bool(_app.get_ui_state()["layout_fits"]), "The life panel fits the viewport")
	await _capture()
	_app.shutdown_session()
	await _wait("shutdown_saved", true)
	_finish()

func _contains_life(fragment: String, timeout_seconds: float) -> void:
	var deadline: int = Time.get_ticks_msec() + int(timeout_seconds * 1000)
	while Time.get_ticks_msec() < deadline:
		if str(_app.get_ui_state()["life_text"]).contains(fragment):
			return
		await process_frame
	_check(false, "Missing visible life state: " + fragment)

func _finish() -> void:
	if _errors.is_empty():
		print("UI_SMOKE_PASS: real rest, private needs, delivered water/tool, actual care, pause, reconnect")
	quit(0 if _errors.is_empty() else 1)
