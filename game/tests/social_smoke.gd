extends "res://tests/lifecycle_smoke.gd"
## Real public invitations and physical fulfillment with labeled model replies.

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
	_app.set_activity_page(2)
	_check(bool(_app.get_ui_state()["social_visible"]), "The public social panel is selectable")
	_app.submit_intervention("从社区服务点送来一份自愿在公共桌旁稍坐的邀请。")
	await _wait("admin_status", "executing")
	_check(not str(_app.get_ui_state()["social_text"]).contains("已履行"), "An invitation does not itself fulfill a promise")
	await _contains_social("婉拒", 15.0)
	_check(str(_app.get_ui_state()["social_text"]).contains("愿意参加"), "Different NPCs give independent responses")
	await _contains_social("已履行", 20.0)
	_check(str(_app.get_ui_state()["social_text"]).contains("已停留 3.0 / 3.0 秒"), "Fulfillment requires actual time at the facility")
	await _capture("-invitation")
	_app.submit_intervention("让大家公开讨论如何轮流使用长椅，由有权限的人决定是否授权。")
	await _wait("admin_status", "executing")
	await _contains_social("反对现有方案", 20.0)
	await _contains_social("规则已生效", 20.0)
	_check(str(_app.get_ui_state()["social_text"]).contains("已由"), "Activation records the actual owner authorization")
	await _contains_social("等候空位", 10.0)
	_check(_app.get_ui_state()["outcome"] == "challenge", "Votes and rules do not directly change M")
	_app.pause_session(true)
	await _wait("paused", true)
	await _capture()
	_app.reconnect_service()
	await _wait("event_ready", true)
	_check(_app.get_ui_state()["event_id"] == identity, "Reconnection preserves social history")
	_check(str(_app.get_ui_state()["social_text"]).contains("已履行"), "Real commitments remain recorded")
	_check(bool(_app.get_ui_state()["layout_fits"]), "The social panel fits the viewport")
	_app.shutdown_session()
	await _wait("shutdown_saved", true)
	_finish()

func _contains_social(fragment: String, timeout_seconds: float) -> void:
	var deadline: int = Time.get_ticks_msec() + int(timeout_seconds * 1000)
	while Time.get_ticks_msec() < deadline:
		if str(_app.get_ui_state()["social_text"]).contains(fragment):
			return
		await process_frame
	_check(false, "Missing visible social state: " + fragment)

func _finish() -> void:
	if _errors.is_empty():
		print("UI_SMOKE_PASS: voluntary invitation, real promise, dissent, authorized rule, queue, reconnect")
	quit(0 if _errors.is_empty() else 1)
