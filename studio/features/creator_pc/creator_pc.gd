class_name CreatorPC
extends Node3D

@export var session_controller_path: NodePath = ^"PCSessionController"
@export_range(0.5, 20.0, 0.1) var interaction_radius: float = 2.5
@export var require_player_nearby: bool = true

var _controller: PCSessionController
var _progress_bar: ProgressBar
var _mode_panel: Control
var _result_panel: Control
var _result_label: Label

func _ready() -> void:
	_controller = get_node_or_null(session_controller_path) as PCSessionController
	if _controller == null:
		push_error("CreatorPC requires a PCSessionController child")
		set_process_unhandled_input(false)
		return
	if not _controller.has_method("interact_with_e_key"):
		push_error("CreatorPC session controller must expose interact_with_e_key()")
		set_process_unhandled_input(false)
		return
	_progress_bar = get_node_or_null("%ProgressBar") as ProgressBar
	_mode_panel = get_node_or_null("%ModePanel") as Control
	_result_panel = get_node_or_null("%ResultPanel") as Control
	_result_label = get_node_or_null("%ResultLabel") as Label
	_controller.state_changed.connect(_on_state_changed)
	_controller.progress_changed.connect(_on_progress_changed)
	_controller.mode_selection_opened.connect(_on_mode_selection_opened)
	_controller.publication_ready.connect(_on_publication_ready)
	_on_state_changed(PCSessionController.State.IDLE, PCSessionController.State.IDLE)

func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("interact") or _is_physical_e_press(event):
		if not event.is_echo():
			try_interact()
			get_viewport().set_input_as_handled()

func _is_physical_e_press(event: InputEvent) -> bool:
	if not (event is InputEventKey):
		return false
	var key_event: InputEventKey = event as InputEventKey
	return key_event.pressed and not key_event.echo and key_event.physical_keycode == KEY_E

func try_interact() -> bool:
	if _controller == null or _controller.is_busy():
		return false
	if require_player_nearby and not _is_player_nearby():
		return false
	_controller.interact_with_e_key()
	return true

func _is_player_nearby() -> bool:
	var player: Node3D = get_tree().get_first_node_in_group("player") as Node3D
	if player == null:
		return false
	return global_position.distance_to(player.global_position) <= interaction_radius

func choose_live() -> void:
	if _controller != null:
		_controller.choose_mode(PCSessionController.Mode.LIVE)

func choose_video() -> void:
	if _controller != null:
		_controller.choose_mode(PCSessionController.Mode.VIDEO)

func cancel_session() -> void:
	if _controller != null:
		_controller.cancel_session(&"player_cancel")

func _on_state_changed(_previous: PCSessionController.State, current: PCSessionController.State) -> void:
	if is_instance_valid(_mode_panel):
		_mode_panel.visible = current == PCSessionController.State.MODE_SELECT
	var in_progress: bool = current in [
		PCSessionController.State.LIVE_RUNNING,
		PCSessionController.State.VIDEO_RECORDING,
		PCSessionController.State.EDITING_PROGRESS
	]
	if is_instance_valid(_progress_bar):
		_progress_bar.visible = in_progress
	if is_instance_valid(_result_panel):
		_result_panel.visible = current == PCSessionController.State.RESULT

func _on_progress_changed(value: float) -> void:
	if is_instance_valid(_progress_bar):
		_progress_bar.value = value

func _on_mode_selection_opened(_session_id: String) -> void:
	if is_instance_valid(_mode_panel):
		_mode_panel.visible = true

func _on_publication_ready(
	_session_id: String,
	mode_id: StringName,
	views: int,
	money_gain: int,
	subscribers_gain: int
) -> void:
	if is_instance_valid(_result_label):
		_result_label.text = "Publié (%s) : %d vues | +$%d | +%d abonnés" % [
			String(mode_id), views, money_gain, subscribers_gain
		]
