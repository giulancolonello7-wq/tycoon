extends Node3D

signal hit_rewarded(reward: int, total_hits: int)
signal hit_rejected(reason: StringName)

@export_range(0.0, 10.0, 0.05) var hit_cooldown_seconds: float = 0.35

var total_hits: int = 0
var _hit_locked: bool = false
var _economy: Node

func _ready() -> void:
	add_to_group("interactable")
	_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		push_error("CentralCashBox1D requires the EconomyService autoload")

func try_interact() -> bool:
	return register_hit()

func get_interact_prompt() -> String:
	return "[E] Central box (+$1)"

func register_hit() -> bool:
	if _hit_locked:
		return false
	if _economy == null:
		_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		hit_rejected.emit(&"economy_unavailable")
		return false
	_hit_locked = true
	total_hits += 1
	_economy.call("add_money", 1, &"central_cash_box_manual_hit")
	hit_rewarded.emit(1, total_hits)
	_start_cooldown()
	return true

func _start_cooldown() -> void:
	await get_tree().create_timer(maxf(hit_cooldown_seconds, 0.0)).timeout
	if not is_inside_tree():
		return
	_hit_locked = false
