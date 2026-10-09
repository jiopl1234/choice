extends "res://tests/ui_smoke.gd"
## Genuine HTTP responses are delayed at the test server's network boundary.

var _fault_status: Dictionary = {}

func _run() -> void:
	_app = (load("res://scenes/main.tscn") as PackedScene).instantiate() as Control
	root.add_child(_app)
	await _wait_for("catalog_ready", 12.0)
	_app.enter_catalog_event(0)
	await _wait_for("event_ready", 12.0)
	var original: String = _app.get_ui_state()["event_id"]
	_app.select_npc(_app.get_ui_state()["first_npc_id"])
	await _fault({"action": "arm", "mode": "hold", "suffix": "/snapshot", "query": "view=full"})
	_app.set_information_mode(true)
	await _wait_held()
	_app.set_information_mode(false)
	_check(int(_app.get_ui_state()["selected_memory_count"]) == 0, "Limited mode clears private fields synchronously")
	await _fault({"action": "release"})
	await _wait_for("limited_ready", 10.0)
	_check(int(_app.get_ui_state()["selected_memory_count"]) == 0, "Late full response must not reveal private memories")
	_check(not str(_app.get_ui_state()["reason_text"]).contains("私有评价标记"), "Late full response cannot restore a private M explanation")
	# A different scene can arrive before the old snapshot completes.
	await _fault({"action": "arm", "mode": "hold", "suffix": "/snapshot", "query": "view=full"})
	_app.set_information_mode(true)
	await _wait_held()
	_app.set_information_mode(false)
	_app.enter_catalog_event(1)
	await _wait_for("event_ready", 10.0)
	var second: String = _app.get_ui_state()["event_id"]
	_check(second != original, "A distinct ordinary event must be entered")
	await _fault({"action": "release"})
	await create_timer(0.5).timeout
	_check(str(_app.get_ui_state()["event_id"]) == second, "Old event response must not overwrite the new scene")
	_check(int(_app.get_ui_state()["selected_memory_count"]) == 0, "Scene switching clears the previous person's private view")
	_app.enter_saved_event(original)
	await _wait_for("event_ready", 10.0)
	# Capture a genuine old snapshot, then repeat it after time has advanced.
	await _fault({"action": "arm", "mode": "capture", "suffix": "/snapshot"})
	await create_timer(0.8).timeout
	var earlier: int = _app.get_ui_state()["simulation_time_ms"]
	await create_timer(0.8).timeout
	var current: int = _app.get_ui_state()["simulation_time_ms"]
	_check(current > earlier, "Authority must advance before the stale replay")
	await _fault({"action": "arm", "mode": "replay", "suffix": "/snapshot"})
	var observe_until := Time.get_ticks_msec() + 900
	while Time.get_ticks_msec() < observe_until:
		_check(int(_app.get_ui_state()["simulation_time_ms"]) >= current, "Stale response cannot rewind the visible clock")
		await process_frame
	# Lose the HTTP receipt after the real authority has accepted the action.
	await _fault({"action": "arm", "mode": "drop", "suffix": "/interventions", "method": "POST"})
	_app.submit_intervention("送一张现有长椅到公共长椅旁。")
	await _wait_status("admin_status", "unconfirmed")
	_app.submit_intervention("送一张现有长椅到公共长椅旁。")
	await _wait_for("admin_answered", 10.0)
	await create_timer(0.8).timeout
	await _fault({})
	var receipts: Array = _fault_status.get("admin_receipts", [])
	_check(receipts.size() == 2 and receipts[0] == receipts[1], "Retry must use the same authority receipt")
	_check(int(_app.get_ui_state()["intervention_count"]) == 1, "Lost acknowledgement cannot create a second intervention")
	_check(int(_app.get_ui_state()["delivery_count"]) == 1, "Lost acknowledgement cannot duplicate a delivery")
	await _fault({"action": "arm", "mode": "drop", "suffix": "/snapshot"})
	await _wait_status("connected", false)
	_app.reconnect_service()
	await _wait_for("event_ready", 10.0)
	_check(str(_app.get_ui_state()["event_id"]) == original, "Reconnect restores the same event")
	# Dispose a real scene while a response is still in flight.
	await _fault({"action": "arm", "mode": "hold", "suffix": "/snapshot", "query": "view=full"})
	_app.set_information_mode(true)
	await _wait_held()
	_app.queue_free()
	await process_frame
	await _fault({"action": "release"})
	await create_timer(0.2).timeout
	_app = (load("res://scenes/main.tscn") as PackedScene).instantiate() as Control
	root.add_child(_app)
	await _wait_for("catalog_ready", 10.0)
	_app.enter_catalog_event(0)
	await _wait_for("event_ready", 10.0)
	_check(str(_app.get_ui_state()["event_id"]) == original, "Recreated view reuses the bound candidate")
	_check(int(_app.get_ui_state()["intervention_count"]) == 1, "View disposal must not resubmit old commands")
	await _fault({})
	_check(int(_fault_status.get("hits", 0)) == 7 and int(_fault_status.get("released", 0)) == 3, "All seven actual response faults, including three delayed responses, must have occurred")
	_app.shutdown_session()
	await _wait_for("shutdown_saved", 10.0)
	if _errors.is_empty():
		print("UI_RECOVERY_PASS: delayed private/event responses, stale snapshot, lost receipt, reconnect, disposed view")
	quit(0 if _errors.is_empty() else 1)

func _fault(command: Dictionary) -> void:
	var request := HTTPRequest.new()
	request.timeout = 5
	root.add_child(request)
	var headers := PackedStringArray(["Content-Type: application/json", "Authorization: Bearer " + OS.get_environment("CHOICE_SESSION_TOKEN")])
	var error := request.request(OS.get_environment("CHOICE_API_URL") + "/_test/network", headers, HTTPClient.METHOD_POST, JSON.stringify(command))
	_check(error == OK, "Fault boundary must be reachable")
	var reply: Array = await request.request_completed
	request.queue_free()
	_check(reply[1] == 200, "Fault command must be accepted")
	_fault_status = JSON.parse_string((reply[3] as PackedByteArray).get_string_from_utf8())

func _wait_held() -> void:
	var deadline := Time.get_ticks_msec() + 4500
	while Time.get_ticks_msec() < deadline:
		await _fault({})
		if bool(_fault_status.get("held", false)):
			return
		await create_timer(0.03).timeout
	_check(false, "A real response must reach the delay boundary")

func _wait_status(field: String, value: Variant) -> void:
	var deadline := Time.get_ticks_msec() + 4500
	while Time.get_ticks_msec() < deadline:
		if _app.get_ui_state().get(field) == value:
			return
		await process_frame
	_check(false, "Expected %s=%s from the actual client" % [field, value])
