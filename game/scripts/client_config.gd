extends RefCounted
## Environment takes precedence over optional user://connection.cfg.
## Credentials never enter scene labels, application snapshots, or log messages.

var endpoint: String = "http://127.0.0.1:8765"
var token: String = ""
var error: String = ""

func load_settings() -> void:
	var config := ConfigFile.new()
	if config.load("user://connection.cfg") == OK:
		endpoint = str(config.get_value("service", "endpoint", endpoint))
		token = str(config.get_value("service", "token", ""))
	if OS.has_environment("CHOICE_API_URL"):
		endpoint = OS.get_environment("CHOICE_API_URL")
	if OS.has_environment("CHOICE_SESSION_TOKEN"):
		token = OS.get_environment("CHOICE_SESSION_TOKEN")
	endpoint = endpoint.strip_edges().trim_suffix("/")
	token = token.strip_edges()
	var url_pattern := RegEx.new()
	url_pattern.compile("^https?://(\\[[0-9A-Fa-f:]+\\]|[a-zA-Z0-9.-]+)(:[0-9]{1,5})?$")
	if url_pattern.search(endpoint) == null:
		error = "服务地址格式无效：请设置 CHOICE_API_URL 为 http(s)://主机:端口。"
	elif token.is_empty():
		error = "缺少本地会话凭证：请通过启动器或 CHOICE_SESSION_TOKEN 设置后重新连接。"
	elif token.contains("\n") or token.contains("\r"):
		error = "本地会话凭证格式无效，请重新配置。"
