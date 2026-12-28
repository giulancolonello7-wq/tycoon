class_name Player3D
extends CharacterBody3D

signal focus_changed(target: Node3D, prompt: String)
signal interact_requested(target: Node3D)

@export var move_speed: float = 5.0
@export var jump_velocity: float = 5.5
@export_range(0.05, 2.0, 0.01) var mouse_sensitivity: float = 0.0025
@export_range(10.0, 89.0, 1.0) var max_pitch_degrees: float = 80.0
@export var interact_distance: float = 3.0

@onready var camera_pivot: Node3D = $CameraPivot
@onready var camera: Camera3D = $CameraPivot/Camera3D
@onready var interaction_ray: RayCast3D = $CameraPivot/InteractionRay

var _gravity: float = 9.8
var _current_target: Node3D
var _current_prompt: String = ""
var _pitch: float = 0.0

func _ready() -> void:
	add_to_group("player")
	_gravity = float(ProjectSettings.get_setting("physics/3d/default_gravity", 9.8))
	interaction_ray.target_position = Vector3(0.0, 0.0, -interact_distance)
	interaction_ray.enabled = true
	interaction_ray.collide_with_areas = true
	interaction_ray.collide_with_bodies = true
	if DisplayServer.get_name() != "headless":
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion:
		var motion: InputEventMouseMotion = event as InputEventMouseMotion
		# Fallback sûr : si la souris n'est pas capturée, on ignore le mouvement.
		if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
			rotate_y(-motion.relative.x * mouse_sensitivity)
			_pitch = clampf(
				_pitch - motion.relative.y * mouse_sensitivity,
				deg_to_rad(-max_pitch_degrees),
				deg_to_rad(max_pitch_degrees)
			)
			camera_pivot.rotation.x = _pitch
		return
	if event is InputEventMouseButton:
		var button_event: InputEventMouseButton = event as InputEventMouseButton
		if button_event.pressed and button_event.button_index == MOUSE_BUTTON_LEFT and Input.mouse_mode != Input.MOUSE_MODE_CAPTURED:
			Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
			get_viewport().set_input_as_handled()
		return
	if event.is_action_pressed("ui_cancel"):
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
		return
	if event.is_action_pressed("interact") and not event.is_echo():
		_try_interact()
		get_viewport().set_input_as_handled()

func _physics_process(delta: float) -> void:
	if not is_on_floor():
		velocity.y -= _gravity * delta
	elif velocity.y < 0.0:
		velocity.y = 0.0

	if Input.is_action_just_pressed("jump") and is_on_floor():
		velocity.y = jump_velocity

	var input_vector: Vector2 = Input.get_vector("move_left", "move_right", "move_forward", "move_back")
	var direction: Vector3 = _camera_relative_direction(input_vector)
	if direction.length_squared() > 0.001:
		velocity.x = direction.x * move_speed
		velocity.z = direction.z * move_speed
	else:
		velocity.x = move_toward(velocity.x, 0.0, move_speed)
		velocity.z = move_toward(velocity.z, 0.0, move_speed)

	move_and_slide()
	_update_focus()
	_update_prompt()

func _camera_relative_direction(input_vector: Vector2) -> Vector3:
	if input_vector.length_squared() <= 0.0001:
		return Vector3.ZERO
	var camera_basis: Basis = camera.global_transform.basis
	var forward: Vector3 = -camera_basis.z
	forward.y = 0.0
	if forward.length_squared() <= 0.0001:
		forward = -global_transform.basis.z
	forward = forward.normalized()
	var right: Vector3 = camera_basis.x
	right.y = 0.0
	if right.length_squared() <= 0.0001:
		right = global_transform.basis.x
	right = right.normalized()
	return (right * input_vector.x - forward * input_vector.y).normalized()

func _update_focus() -> void:
	interaction_ray.force_raycast_update()
	var collider: Object = interaction_ray.get_collider()
	var target: Node3D = _resolve_interactable(collider)
	if target != _current_target:
		_current_target = target
		_current_prompt = _prompt_for(target)
		focus_changed.emit(_current_target, _current_prompt)

func _resolve_interactable(collider: Object) -> Node3D:
	var node: Node = collider as Node
	while node != null:
		if node is Node3D and (node.is_in_group("interactable") or node.is_in_group("claim_pad")):
			return node as Node3D
		node = node.get_parent()
	return null

func _prompt_for(target: Node3D) -> String:
	if target == null:
		return ""
	if target.is_in_group("claim_pad"):
		return "[E] Claim pad studio"
	if target.has_method("get_interact_prompt"):
		return str(target.call("get_interact_prompt"))
	return "[E] Interact"

func _update_prompt() -> void:
	var target_now: Node3D = _resolve_interactable(interaction_ray.get_collider())
	if target_now == null and _current_target != null:
		_current_target = null
		_current_prompt = ""
		focus_changed.emit(null, "")
	elif target_now != _current_target:
		_current_target = target_now
		_current_prompt = _prompt_for(target_now)
		focus_changed.emit(_current_target, _current_prompt)

func _try_interact() -> void:
	if _current_target == null:
		return
	if _current_target.has_method("try_interact"):
		_current_target.call("try_interact")
	interact_requested.emit(_current_target)

func get_current_target() -> Node3D:
	return _current_target
