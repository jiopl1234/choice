extends Node
## HTTPRequest callbacks are delivered by Godot's main loop; no worker touches UI.
signal completed(kind: String, context: Dictionary, body: Dictionary)
signal failed(kind: String, context: Dictionary, message: String)

var endpoint: String
var session_token: String
var _requests: Array[HTTPRequest] = []

func configure(service_url: String, token: String) -> void:
	cancel_all()
	endpoint = service_url
	session_token = token

func send(kind: String, path: String, method: int, payload: Dictionary, context: Dictionary) -> void:
	if _requests.size() >= 8:
		failed.emit(kind, context, "连接请求过多，请稍后重试。")
		return
	var request := HTTPRequest.new()
	request.timeout = 8.0
	request.body_size_limit = 2 * 1024 * 1024
	# Keep native networking and its signal dispatch on the scene thread.
	request.use_threads = false
	add_child(request)
	_requests.append(request)
	request.request_completed.connect(_on_completed.bind(request, kind, context), CONNECT_ONE_SHOT)
	var headers := PackedStringArray(["Accept: application/json"])
	if not session_token.is_empty():
		headers.append("Authorization: Bearer " + session_token)
	var data: String = ""
	if method != HTTPClient.METHOD_GET:
		headers.append("Content-Type: application/json")
		data = JSON.stringify(payload)
	var result := request.request(endpoint + path, headers, method, data)
	if result != OK:
		_requests.erase(request)
		request.queue_free()
		failed.emit(kind, context, "无法发起连接（错误 %d），请检查服务地址。" % result)

func cancel_all() -> void:
	for request in _requests:
		request.cancel_request()
		request.queue_free()
	_requests.clear()

func _on_completed(result: int, code: int, _headers: PackedStringArray, bytes: PackedByteArray, request: HTTPRequest, kind: String, context: Dictionary) -> void:
	_requests.erase(request)
	request.queue_free()
	if result != HTTPRequest.RESULT_SUCCESS:
		failed.emit(kind, context, "无法连接本地服务或请求超时。请启动服务，再点击重新连接。")
		return
	if code == 401 or code == 403:
		failed.emit(kind, context, "会话凭证被拒绝，请使用本次服务启动生成的 CHOICE_SESSION_TOKEN。")
		return
	if code < 200 or code >= 300:
		# Arbitrary server bodies may include secrets or diagnostics; do not echo them.
		failed.emit(kind, context, "服务返回 HTTP %d；请求未确认，请检查服务状态后重试。" % code)
		return
	var json := JSON.new()
	if json.parse(bytes.get_string_from_utf8()) != OK or not json.data is Dictionary:
		failed.emit(kind, context, "服务响应不是有效 JSON 对象；当前状态未被覆盖。")
		return
	completed.emit(kind, context, json.data as Dictionary)
