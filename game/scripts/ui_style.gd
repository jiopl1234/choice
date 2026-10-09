extends RefCounted

const INK := Color("263e38")
const MUTED := Color("63756f")
const PAPER := Color("fbfcf8")
const GREEN := Color("3e7867")
const LINE := Color("dce5da")

static func build_theme() -> Theme:
	var theme := Theme.new()
	var font := SystemFont.new()
	font.font_names = PackedStringArray(["Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "sans-serif"])
	theme.default_font = font
	theme.default_font_size = 16
	theme.set_color("font_color", "Label", INK)
	theme.set_color("font_color", "Button", INK)
	theme.set_color("font_hover_color", "Button", INK)
	theme.set_color("font_disabled_color", "Button", MUTED)
	theme.set_constant("separation", "VBoxContainer", 12)
	theme.set_constant("separation", "HBoxContainer", 12)
	theme.set_stylebox("panel", "PanelContainer", box(PAPER, 16, LINE))
	theme.set_stylebox("normal", "Button", box(Color("eef3eb"), 10, LINE))
	theme.set_stylebox("hover", "Button", box(Color("e1edde"), 10, GREEN))
	theme.set_stylebox("pressed", "Button", box(Color("d0e3d5"), 10, GREEN))
	theme.set_stylebox("disabled", "Button", box(Color("f0f1ed"), 10, LINE))
	theme.set_stylebox("focus", "Button", box(Color(0, 0, 0, 0), 10, GREEN, 2))
	theme.set_stylebox("normal", "LineEdit", box(Color("f6f7f1"), 8, LINE))
	theme.set_stylebox("normal", "TextEdit", box(Color("f6f7f1"), 8, LINE))
	theme.set_color("font_color", "LineEdit", INK)
	theme.set_color("font_color", "TextEdit", INK)
	theme.set_color("font_placeholder_color", "TextEdit", MUTED)
	theme.set_stylebox("background", "ProgressBar", box(Color("e4e9dd"), 7, Color(0, 0, 0, 0)))
	theme.set_stylebox("fill", "ProgressBar", box(GREEN, 7, Color(0, 0, 0, 0)))
	return theme

static func box(fill: Color, radius: int, border: Color, border_width: int = 1) -> StyleBoxFlat:
	var style := StyleBoxFlat.new()
	style.bg_color = fill
	style.set_corner_radius_all(radius)
	style.set_border_width_all(border_width)
	style.border_color = border
	style.content_margin_left = 14
	style.content_margin_right = 14
	style.content_margin_top = 10
	style.content_margin_bottom = 10
	return style

static func label(text: String, font_size: int = 16, muted: bool = false) -> Label:
	var node := Label.new()
	node.text = text
	node.add_theme_font_size_override("font_size", font_size)
	if muted:
		node.add_theme_color_override("font_color", MUTED)
	node.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	return node

static func panel(child: Control) -> PanelContainer:
	var node := PanelContainer.new()
	node.add_child(child)
	return node
