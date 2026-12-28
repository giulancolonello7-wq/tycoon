class_name HudMain
extends CanvasLayer

signal mode_selected(mode_id: StringName)
signal cancel_requested

@onready var money_label: Label = %MoneyLabel
@onready var subscribers_label: Label = %SubscribersLabel
@onready var prompt_label: Label = %PromptLabel
@onready var mode_panel: PanelContainer = %ModePanel
@onready var progress_bar: ProgressBar = %ProgressBar
@onready var result_panel: PanelContainer = %ResultPanel
@onready var result_label: Label = %ResultLabel
@onready var toast_panel: PanelContainer = %ToastPanel
@onready var toast_label: Label = %ToastLabel

# Miroir de PCSessionController.State (évite un couplage de compilation check-only).
const STATE_IDLE: int = 0
const STATE_MODE_SELECT: int = 1
const STATE_LIVE_RUNNING: int = 2
const STATE_VIDEO_RECORDING: int = 3
const STATE_EDITING_PROGRESS: int = 4
const STATE_RESULT: int = 5
const STATE_COOLDOWN: int = 6
@onready var live_button: Button = %LiveButton
@onready var video_button: Button = %VideoButton
@onready var cancel_button: Button = %CancelButton

var _economy: Node
var _controller: Node
var _activated: bool = false
var _displayed_subscribers: int = 0
var _prompt_serial: int = 0
var _has_focus_prompt: bool = false
var _focus_prompt_text: String = ""
var _toast_serial: int = 0

const COLOR_TOAST_TEXT: Color = Color(0.956863, 0.956863, 0.964706, 1.0)
const COLOR_TOAST_ERROR: Color = Color(1.0, 0.42, 0.42, 1.0)

func _ready() -> void:
	mode_panel.visible = false
	progress_bar.visible = false
	result_panel.visible = false
	prompt_label.visible = false
	toast_panel.visible = false
	progress_bar.value = 0.0
	live_button.pressed.connect(_on_live_pressed)
	video_button.pressed.connect(_on_video_pressed)
	cancel_button.pressed.connect(_on_cancel_pressed)

func activate(controller: Node) -> void:
	if _activated:
		return
	_activated = true
	_controller = controller
	_economy = get_node("/root/EconomyService")
	_economy.connect(&"money_changed", _on_money_changed)
	_economy.connect(&"subscribers_changed", _on_subscribers_changed)
	_economy.connect(&"profile_restored", _on_profile_restored)
	_controller.connect(&"state_changed", _on_controller_state_changed)
	_controller.connect(&"progress_changed", _on_progress_changed)
	_controller.connect(&"publication_ready", _on_publication_ready)
	_refresh_from_economy()
	_apply_controller_state(int(_controller.call("get_state")))

func set_prompt(text: String) -> void:
	_prompt_serial += 1
	_has_focus_prompt = not text.is_empty()
	_focus_prompt_text = text
	if text.is_empty():
		prompt_label.visible = false
	else:
		prompt_label.text = text
		prompt_label.visible = true

func flash_prompt(text: String) -> void:
	_prompt_serial += 1
	var serial: int = _prompt_serial
	prompt_label.text = text
	prompt_label.visible = true
	var timer: SceneTreeTimer = get_tree().create_timer(2.5)
	timer.timeout.connect(_on_flash_prompt_timeout.bind(serial), CONNECT_ONE_SHOT)

func _on_flash_prompt_timeout(serial: int) -> void:
	if not is_inside_tree() or serial != _prompt_serial:
		return
	if _has_focus_prompt:
		prompt_label.text = _focus_prompt_text
		prompt_label.visible = true
	else:
		prompt_label.visible = false

func show_toast(text: String, is_error: bool = false) -> void:
	_toast_serial += 1
	var serial: int = _toast_serial
	toast_label.text = text
	# Même typographie (thème LabelSettings/Theme partagé) : seule la couleur change.
	toast_label.modulate = COLOR_TOAST_ERROR if is_error else COLOR_TOAST_TEXT
	toast_panel.theme_type_variation = &"ToastErrorPanel" if is_error else &"ToastPanel"
	toast_panel.visible = true
	var timer: SceneTreeTimer = get_tree().create_timer(3.0)
	timer.timeout.connect(_on_toast_timeout.bind(serial), CONNECT_ONE_SHOT)

func _on_toast_timeout(serial: int) -> void:
	if not is_inside_tree() or serial != _toast_serial:
		return
	toast_panel.visible = false

func _refresh_from_economy() -> void:
	if _economy == null:
		return
	_update_money(int(_economy.get("money")))
	_update_subscribers(int(_economy.get("subscribers")))

func _update_money(current: int) -> void:
	money_label.text = "Argent : $%d" % maxi(current, 0)

func _update_subscribers(current: int) -> void:
	# Les abonnés sont un total à vie : l'affichage ne régresse jamais.
	_displayed_subscribers = maxi(_displayed_subscribers, current)
	subscribers_label.text = "Abonnés : %d" % _displayed_subscribers

func _on_money_changed(current: int, _delta: int, _reason: StringName) -> void:
	_update_money(current)

func _on_subscribers_changed(current: int, _gained: int, _reason: StringName) -> void:
	_update_subscribers(current)

func _on_profile_restored(money: int, subscribers: int) -> void:
	_update_money(money)
	_update_subscribers(subscribers)

func _on_controller_state_changed(_previous: int, current: int) -> void:
	_apply_controller_state(current)

func _apply_controller_state(state: int) -> void:
	mode_panel.visible = state == STATE_MODE_SELECT
	progress_bar.visible = state in [
		STATE_LIVE_RUNNING,
		STATE_VIDEO_RECORDING,
		STATE_EDITING_PROGRESS
	]
	result_panel.visible = state == STATE_RESULT
	if state != STATE_RESULT and not result_label.text.is_empty():
		result_label.text = ""
	if state == STATE_LIVE_RUNNING:
		set_prompt("LIVE en cours...")
	elif state == STATE_VIDEO_RECORDING:
		set_prompt("Enregistrement vidéo...")
	elif state == STATE_EDITING_PROGRESS:
		set_prompt("Montage en cours...")

func _on_progress_changed(value: float) -> void:
	progress_bar.value = clampf(value, 0.0, 100.0)

func _on_publication_ready(
	_session_id: String,
	mode_id: StringName,
	views: int,
	money_gain: int,
	subscribers_gain: int
) -> void:
	result_label.text = "Publié (%s)\n%d vues  |  +$%d  |  +%d abonnés" % [
		String(mode_id), views, money_gain, subscribers_gain
	]

func _on_live_pressed() -> void:
	mode_selected.emit(&"LIVE")

func _on_video_pressed() -> void:
	mode_selected.emit(&"VIDEO")

func _on_cancel_pressed() -> void:
	cancel_requested.emit()
