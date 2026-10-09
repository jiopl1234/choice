extends SceneTree
## Player entry uses the real preparation queue; only models are authored fixtures.

var _app: Control
var _errors: PackedStringArray = []

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	_app = (load("res://scenes/main.tscn") as PackedScene).instantiate() as Control
	root.add_child(_app)
	await _wait("catalog_ready", true)
	_app.enter_catalog_event(0)
	await _wait("preparation_active", true, 5.0)
	_check(not bool(_app.get_ui_state().get("event_ready", false)), "A candidate must not become playable before preparation")
	if _errors.is_empty():
		await _capture("-preparing")
		_app.reconnect_service()
		await _wait("connected", true)
	if _errors.is_empty() and OS.get_environment("CHOICE_UI_SCENARIO") == "generation-retry":
		await _wait("preparation_status", "failed")
		_check(not bool(_app.get_ui_state().get("event_ready", false)), "Invalid generated content must not leave a partial event")
		_check(bool(_app.get_ui_state().get("can_retry_preparation", false)), "Failed preparation must expose a retry action")
		await _capture("-failed")
		_app.retry_preparation()
	if _errors.is_empty():
		await _wait("event_ready", true)
		var state: Dictionary = _app.get_ui_state()
		_check(str(state.get("title_text", "")).contains("小桌旁新的一天"), "Only validated generated details may become the event")
		_check(str(state.get("connection_text", "")).contains("固定模型替身"), "Fixture mode must stay visible")
		var identity: String = str(state.get("event_id", ""))
		_app.enter_catalog_event(0)
		await _wait("event_ready", true)
		_check(str(_app.get_ui_state().get("event_id", "")) == identity, "A bound candidate must reopen the same event without resampling")
		_app.reconnect_service()
		await _wait("event_ready", true)
		_check(str(_app.get_ui_state().get("event_id", "")) == identity, "Reconnect must preserve the generated event")
		await _capture()
	_app.shutdown_session()
	await _wait("shutdown_saved", true)
	if _errors.is_empty():
		print("UI_SMOKE_PASS: generation progress, validation, retry, candidate binding, reconnect, save")
	quit(0 if _errors.is_empty() else 1)

func _wait(key: String, value: Variant, seconds: float = 12.0) -> void:
	var deadline: int = Time.get_ticks_msec() + int(seconds * 1000)
	while Time.get_ticks_msec() < deadline:
		if _app.get_ui_state().get(key) == value:
			return
		await process_frame
	_check(false, "Timed out for %s=%s; UI=%s" % [key, str(value), str(_app.get_ui_state())])

func _check(passed: bool, message: String) -> void:
	if not passed:
		_errors.append(message)
		push_error(message)

func _capture(suffix: String = "") -> void:
	if not OS.has_environment("CHOICE_CAPTURE_PATH"):
		return
	var path: String = OS.get_environment("CHOICE_CAPTURE_PATH")
	if not suffix.is_empty():
		path = path.get_basename() + suffix + ".png"
	DirAccess.make_dir_recursive_absolute(path.get_base_dir())
	await process_frame
	await process_frame
	_check(bool(_app.get_ui_state().get("layout_fits", false)), "Preparation controls must fit the viewport")
	await RenderingServer.frame_post_draw
	_check(root.get_texture().get_image().save_png(path) == OK, "The generated scene must render and save")
	print("UI_CAPTURE: " + path)
