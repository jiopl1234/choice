extends "res://tests/social_smoke.gd"
## The real cancel button must remain usable after an invitation was delivered.

func _run() -> void:
	_app = (load("res://scenes/main.tscn") as PackedScene).instantiate() as Control
	root.add_child(_app)
	await _wait("catalog_ready", true)
	_app.enter_catalog_event(0)
	await _wait("event_ready", true)
	if not bool(_app.get_ui_state().get("event_ready", false)):
		_finish()
		return
	_app.set_activity_page(2)
	_app.submit_intervention("送达公共桌旁的自愿邀请。")
	await _wait("admin_status", "completed")
	await _contains_social("已承诺", 10.0)
	var available: bool = _app.get_ui_state()["can_cancel"]
	_check(available, "A delivered, still-open invitation must expose the real withdrawal control")
	if not available:
		_app.shutdown_session()
		await _wait("shutdown_saved", true)
		_finish()
		return
	_app.cancel_intervention()
	await _wait("admin_status", "executing")
	_check(not str(_app.get_ui_state()["social_text"]).contains("履行中断"), "The promise is not rewritten before withdrawal notice arrival")
	await _capture("-in-transit")
	await _wait("admin_status", "cancelled", 15.0)
	await _contains_social("已取消", 5.0)
	_check(str(_app.get_ui_state()["social_text"]).contains("履行中断"), "Actual withdrawal preserves and interrupts the old promise")
	_check(str(_app.get_ui_state()["social_text"]).contains("公共桌旁稍坐片刻"), "The invitation history remains visible")
	_check(not bool(_app.get_ui_state()["can_cancel"]), "A completed withdrawal cannot create another cancellation")
	_check(str(_app.get_ui_state()["admin_text"]).contains("已送达") and not str(_app.get_ui_state()["admin_text"]).contains("运输"), "The final withdrawal message reflects actual arrival")
	await _capture()
	_app.shutdown_session()
	await _wait("shutdown_saved", true)
	_finish()

func _finish() -> void:
	if _errors.is_empty():
		print("UI_SMOKE_PASS: posted invitation withdrawal, real notice arrival, preserved promise")
	quit(0 if _errors.is_empty() else 1)
