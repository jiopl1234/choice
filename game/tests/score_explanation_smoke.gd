extends SceneTree
## Real controls, real local authority, authored model replies only.

var _app: Control
var _errors: PackedStringArray = []
const PRIVATE := "我今天仍因过去被忽视而担心，尚未告诉其他人。"

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	_app = (load("res://scenes/main.tscn") as PackedScene).instantiate()
	root.add_child(_app)
	await _wait("catalog_ready")
	_app.enter_catalog_event(0)
	await _wait("event_ready")
	_app.set_information_mode(true)
	await _wait("full_ready")
	_app.set_activity_page(4)
	var score_deadline := Time.get_ticks_msec() + 8000
	while Time.get_ticks_msec() < score_deadline and not str(_app.get_ui_state().get("score_sources_text", "")).contains(PRIVATE):
		await process_frame
	var state: Dictionary = _app.get_ui_state()
	_check(bool(state.get("score_sources_visible", false)), "Player must be able to open score sources")
	var text := str(state.get("score_sources_text", ""))
	_check(text.contains(PRIVATE), "Original private record must be visible in full view")
	_check(text.contains("私有记忆") and text.contains("林阿姨"), "Source must identify privacy and memory owner")
	if OS.get_environment("CHOICE_TEST_REVIEWED_SCORE") == "1":
		_check(text.contains("AI关系评价") and text.contains("正向依据"), "Reviewed opinions must identify their directional sources")
		_check(text.contains("逐项复核") and text.contains("AI意见"), "Source review must be visible without being called a fact certificate")
		_check(text.contains("复核引用") and text.contains("实际人际行动"), "Each review must expose its category and original references")
		if OS.get_environment("CHOICE_TEST_DUPLICATE_SCORE") == "1":
			_check(text.count("第1项来源复核：支持") == 4, "Repeated assessments must each display their shared frozen review")
	else:
		_check(text.contains("AI关系评价") and text.contains("依据不明确"), "Opinions must be labelled as AI evaluations")
	_check(text.contains("[1]"), "Opinions must point to inspectable original sources")
	_check(bool(state.get("layout_fits", false)), "Sources must fit the game layout")
	_app.set_information_mode(false)
	_check(not str(_app.get_ui_state().get("score_sources_text", "")).contains(PRIVATE), "Switch must synchronously clear private sources")
	await _wait("limited_ready")
	_check(not str(_app.get_ui_state().get("score_sources_text", "")).contains(PRIVATE), "Limited snapshot cannot restore private sources")
	_app.shutdown_session()
	await _wait("shutdown_saved")
	for message in _errors:
		printerr(message)
	if _errors.is_empty():
		print("UI_SCORE_SOURCES_PASS")
	quit(0 if _errors.is_empty() else 1)

func _wait(flag: String) -> void:
	var deadline := Time.get_ticks_msec() + 8000
	while Time.get_ticks_msec() < deadline:
		if bool(_app.get_ui_state().get(flag, false)):
			return
		await process_frame
	_errors.append("Timed out: " + flag)

func _check(ok: bool, message: String) -> void:
	if not ok:
		_errors.append(message)
