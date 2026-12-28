class_name PCSessionController
extends Node

enum State { IDLE, MODE_SELECT, LIVE_RUNNING, VIDEO_RECORDING, EDITING_PROGRESS, RESULT, COOLDOWN }
enum Mode { LIVE, VIDEO }

signal state_changed(previous_state: State, current_state: State)
signal progress_changed(progress_0_to_100: float)
signal mode_selection_opened(session_id: String)
signal session_started(session_id: String, mode_id: StringName)
signal publication_ready(session_id: String, mode_id: StringName, views: int, money_gain: int, subscribers_gain: int)
signal session_completed(session_id: String, views: int, money_gain: int, subscribers_gain: int)
signal session_cancelled(session_id: String, reason: StringName)

@export var live_config: PCSessionConfig
@export var video_config: PCSessionConfig
@export_range(0.0, 30.0, 0.1) var result_cooldown_seconds: float = 1.5

var _progress_bar: ProgressBar

var _state: State = State.IDLE
var _active_mode: Mode = Mode.LIVE
var _active_config: PCSessionConfig
var _active_session_id: String = ""
var _payout_committed: bool = false
var _session_sequence: int = 0
var _rng: RandomNumberGenerator = RandomNumberGenerator.new()
var _progress_tween: Tween

func _ready() -> void:
	_rng.randomize()
	_progress_bar = get_node_or_null("%ProgressBar") as ProgressBar
	_set_progress(0.0)

func get_state() -> State:
	return _state

func is_busy() -> bool:
	return _state != State.IDLE

func interact_with_e_key() -> void:
	if _state != State.IDLE:
		return
	_session_sequence += 1
	_active_session_id = "%d_%d_%d" % [int(Time.get_unix_time_from_system()), Time.get_ticks_usec(), _session_sequence]
	_payout_committed = false
	_active_config = null
	_set_progress(0.0)
	_transition(State.MODE_SELECT)
	mode_selection_opened.emit(_active_session_id)

func choose_mode(mode: Mode) -> void:
	if _state != State.MODE_SELECT:
		return
	if mode != Mode.LIVE and mode != Mode.VIDEO:
		cancel_session(&"invalid_mode")
		return

	var session_id: String = _active_session_id
	_active_mode = mode
	if mode == Mode.LIVE:
		_active_config = live_config
		if not _config_is_valid(_active_config, &"LIVE"):
			cancel_session(&"invalid_live_config")
			return
		session_started.emit(session_id, &"LIVE")
		_transition(State.LIVE_RUNNING)
		var live_finished: bool = await _fill_progress_bar(
			_active_config.progress_seconds,
			session_id,
			State.LIVE_RUNNING
		)
		if not live_finished:
			return
	else:
		_active_config = video_config
		if not _config_is_valid(_active_config, &"VIDEO"):
			cancel_session(&"invalid_video_config")
			return
		session_started.emit(session_id, &"VIDEO")
		_transition(State.VIDEO_RECORDING)
		var recording_finished: bool = await _fill_progress_bar(
			_active_config.progress_seconds,
			session_id,
			State.VIDEO_RECORDING
		)
		if not recording_finished:
			return
		# Barre de montage : progression dédiée avant publication.
		_transition(State.EDITING_PROGRESS)
		var editing_finished: bool = await _fill_progress_bar(
			_active_config.editing_seconds,
			session_id,
			State.EDITING_PROGRESS
		)
		if not editing_finished:
			return

	if not is_inside_tree() or _active_session_id != session_id or _payout_committed:
		return
	_commit_session_payout(session_id)

func cancel_session(reason: StringName) -> void:
	if _state == State.IDLE or _state == State.RESULT or _state == State.COOLDOWN:
		return
	if _payout_committed:
		return
	_kill_progress_tween()
	_set_progress(0.0)
	session_cancelled.emit(_active_session_id, reason)
	_active_config = null
	_active_session_id = ""
	_transition(State.IDLE)

func _fill_progress_bar(
	duration_seconds: float,
	session_id: String,
	expected_state: State
) -> bool:
	_kill_progress_tween()
	_set_progress(0.0)
	var duration: float = maxf(duration_seconds, 0.1)
	_progress_tween = create_tween()
	_progress_tween.tween_method(_set_progress, 0.0, 100.0, duration)

	# SceneTreeTimer indépendant : une annulation ne laisse pas la coroutine bloquée.
	await get_tree().create_timer(duration).timeout
	if not is_instance_valid(self) or not is_inside_tree():
		return false
	if _active_session_id != session_id or _state != expected_state:
		return false
	_kill_progress_tween()
	_set_progress(100.0)
	return true

func _kill_progress_tween() -> void:
	if _progress_tween != null and _progress_tween.is_running():
		_progress_tween.kill()
	_progress_tween = null

func _set_progress(value: float) -> void:
	var clamped_value: float = clampf(value, 0.0, 100.0)
	if is_instance_valid(_progress_bar):
		_progress_bar.value = clamped_value
	progress_changed.emit(clamped_value)

func _commit_session_payout(session_id: String) -> void:
	if _payout_committed or _active_config == null or _active_session_id != session_id:
		return
	# Verrou atomique : une session ne peut créditer qu'une seule fois.
	_payout_committed = true
	var quality_multiplier: float = 1.0
	var views: int = _rng.randi_range(_active_config.minimum_views, _active_config.maximum_views)
	views = int(round(float(views) * minf(quality_multiplier, _active_config.quality_multiplier_cap)))
	var money_gain: int = int(floor(float(views) / 1000.0 * _active_config.money_per_1000_views))
	var subscribers_gain: int = maxi(
		_active_config.minimum_subscribers_per_session,
		int(floor(float(views) / 1000.0 * _active_config.subscribers_per_1000_views))
	)
	money_gain = maxi(money_gain, 0)
	subscribers_gain = maxi(subscribers_gain, 0)
	EconomyService.add_money(money_gain, &"pc_session_payout")
	EconomyService.add_subscribers(subscribers_gain, &"pc_session_payout")
	_transition(State.RESULT)
	publication_ready.emit(session_id, StringName(_active_config.mode_id), views, money_gain, subscribers_gain)
	session_completed.emit(session_id, views, money_gain, subscribers_gain)
	await get_tree().create_timer(maxf(result_cooldown_seconds, 0.0)).timeout
	if is_instance_valid(self) and is_inside_tree() and _active_session_id == session_id:
		_active_config = null
		_active_session_id = ""
		_transition(State.COOLDOWN)
		_transition(State.IDLE)

func get_save_state() -> Dictionary:
	return {
		"session_id": _active_session_id,
		"payout_committed": _payout_committed
	}

func restore_save_state(saved_state: Dictionary) -> void:
	var session_id_value: Variant = saved_state.get("session_id", "")
	var payout_value: Variant = saved_state.get("payout_committed", false)
	if typeof(session_id_value) != TYPE_STRING or typeof(payout_value) != TYPE_BOOL:
		push_warning("Invalid saved PC session state; cancelling the unfinished session")
		_reset_to_idle()
		return

	var restored_session_id: String = session_id_value
	var restored_payout_committed: bool = payout_value
	_active_config = null
	_set_progress(0.0)
	if not restored_payout_committed or restored_session_id.is_empty():
		# Session non publiée : annulée au chargement, aucun payout différé.
		_reset_to_idle()
		return

	# Payout déjà crédité dans la sauvegarde : terminer le cooldown sans re-payer.
	_active_session_id = restored_session_id
	_payout_committed = true
	_transition(State.COOLDOWN)
	var cooldown_timer: SceneTreeTimer = get_tree().create_timer(maxf(result_cooldown_seconds, 0.0))
	cooldown_timer.timeout.connect(_on_restored_cooldown_timeout.bind(restored_session_id), CONNECT_ONE_SHOT)

func _reset_to_idle() -> void:
	_active_session_id = ""
	_payout_committed = false
	_active_config = null
	_set_progress(0.0)
	_transition(State.IDLE)

func _on_restored_cooldown_timeout(session_id: String) -> void:
	if not is_instance_valid(self) or not is_inside_tree():
		return
	if _active_session_id != session_id or not _payout_committed:
		return
	_reset_to_idle()

func _config_is_valid(config: PCSessionConfig, expected_mode: StringName) -> bool:
	return config != null and config.is_valid() and config.mode_id == expected_mode

func _transition(next_state: State) -> void:
	var previous_state: State = _state
	_state = next_state
	state_changed.emit(previous_state, _state)
