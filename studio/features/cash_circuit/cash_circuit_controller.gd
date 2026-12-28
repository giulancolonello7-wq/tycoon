class_name CashCircuitController
extends Node3D

signal tier_changed(tier: int, unlocked_pipe_count: int, bill_value: int, interval_seconds: float)
signal pipe_unlocked(pipe_index: int)
signal bill_emitted(pipe_index: int, bill_value: int)
signal bill_collected(pipe_index: int, bill_value: int, pending_cash: int)
signal pending_cash_changed(pending_cash: int)
signal pending_cash_claimed(amount: int, money_total: int)
signal claim_rejected(reason: StringName)

const COLOR_CHARCOAL: Color = Color(0.0666667, 0.0666667, 0.0666667, 1.0)
const COLOR_OFFWHITE: Color = Color(0.956863, 0.956863, 0.964706, 1.0)
const COLOR_YELLOW: Color = Color(1.0, 0.768627, 0.0, 1.0)
const TYCOON_FONT: Font = preload("res://resources/ui/tycoon_font.tres")

@export var instance_id: String = "studio_01_cash_circuit_001"
@export var item_id: StringName = &"micro_cash_machine"
@export_range(1, 5, 1) var initial_tier: int = 1
@export_range(1, 5, 1) var max_pipe_count: int = 5
@export_range(1, 100000000, 1) var base_bill_value: int = 1
@export_range(0.2, 120.0, 0.1) var base_interval_seconds: float = 6.0
@export var level_value_multipliers: Array[float] = [1.0, 2.0, 3.0, 5.0, 8.0]
@export var level_interval_multipliers: Array[float] = [1.0, 0.9, 0.8, 0.7, 0.6]
@export var upgrade_prices_by_level: Array[int] = [0, 250, 750, 2500, 8000]
@export_range(0.1, 20.0, 0.1) var belt_speed_mps: float = 2.5
@export_range(4, 64, 1) var bill_pool_size: int = 24

@onready var pipe_slots: Node3D = %PipeSlots
@onready var collector_target: Marker3D = %CollectorTarget
@onready var pending_cash_label: Label3D = %PendingCashLabel
@onready var claim_pad: Area3D = %ClaimPad
@onready var pool_root: Node3D = %PoolRoot

var _economy: Node
var _tier: int = 1
var _unlocked_pipe_count: int = 1
var _pending_cash: int = 0
var _pipe_elapsed: Array[float] = []
var _spawn_markers: Array[Marker3D] = []
var _pool: Array[Node3D] = []
var _free_bills: Array[Node3D] = []
var _active_bills: Array[Dictionary] = []
var _claim_locked: bool = false
var _config_ok: bool = false

func _ready() -> void:
	add_to_group("interactable")
	_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		push_error("CashCircuitController requires the EconomyService autoload")
	_config_ok = _validate_config()
	if not _config_ok:
		set_process(false)
		return
	_tier = clampi(initial_tier, 1, max_pipe_count)
	_unlocked_pipe_count = clampi(initial_tier, 1, max_pipe_count)
	_pipe_elapsed.resize(max_pipe_count)
	_spawn_markers.resize(max_pipe_count)
	for index in range(max_pipe_count):
		_pipe_elapsed[index] = 0.0
	if claim_pad != null:
		claim_pad.body_entered.connect(_on_claim_pad_body_entered)
	_initialize_bill_pool()
	_apply_tier_visuals()
	_refresh_pending_cash_display()

func _validate_config() -> bool:
	if max_pipe_count < 1 or max_pipe_count > 5:
		push_error("CashCircuit max_pipe_count must be between 1 and 5")
		return false
	if base_bill_value <= 0 or base_interval_seconds <= 0.0:
		push_error("CashCircuit base bill value and interval must be positive")
		return false
	if level_value_multipliers.size() < max_pipe_count:
		push_error("CashCircuit level_value_multipliers is too short")
		return false
	if level_interval_multipliers.size() < max_pipe_count:
		push_error("CashCircuit level_interval_multipliers is too short")
		return false
	if upgrade_prices_by_level.size() < max_pipe_count:
		push_error("CashCircuit upgrade_prices_by_level is too short")
		return false
	if pipe_slots == null or collector_target == null or pending_cash_label == null or claim_pad == null or pool_root == null:
		push_error("CashCircuit scene is missing a required unique node")
		return false
	return true

func _initialize_bill_pool() -> void:
	var bill_material: StandardMaterial3D = StandardMaterial3D.new()
	bill_material.albedo_color = COLOR_YELLOW
	bill_material.roughness = 0.55
	var box_mesh: BoxMesh = BoxMesh.new()
	box_mesh.size = Vector3(0.28, 0.035, 0.15)
	box_mesh.material = bill_material
	for index in range(bill_pool_size):
		var bill: Node3D = Node3D.new()
		bill.name = "PooledBill_%02d" % index
		bill.visible = false
		var bill_mesh: MeshInstance3D = MeshInstance3D.new()
		bill_mesh.mesh = box_mesh
		bill.add_child(bill_mesh)
		var denomination: Label3D = Label3D.new()
		denomination.name = "DenominationLabel"
		denomination.position = Vector3(0.0, 0.09, 0.0)
		denomination.billboard = BaseMaterial3D.BILLBOARD_ENABLED
		denomination.font = TYCOON_FONT
		denomination.font_size = 44
		denomination.pixel_size = 0.0022
		denomination.modulate = COLOR_CHARCOAL
		denomination.outline_size = 6
		denomination.outline_modulate = COLOR_OFFWHITE
		denomination.text = "$0"
		bill.add_child(denomination)
		pool_root.add_child(bill)
		_pool.append(bill)
		_free_bills.append(bill)

func _apply_tier_visuals() -> void:
	for pipe_slot in range(1, max_pipe_count + 1):
		var slot_name: String = "pipe_%d" % pipe_slot
		var pipe_node: Node3D = pipe_slots.get_node_or_null(NodePath(slot_name)) as Node3D
		var enabled: bool = pipe_slot <= _unlocked_pipe_count
		if pipe_node != null:
			pipe_node.visible = enabled
		var marker: Marker3D = null
		if pipe_node != null:
			marker = pipe_node.get_node_or_null("BillSpawn") as Marker3D
		if pipe_slot <= _spawn_markers.size():
			_spawn_markers[pipe_slot - 1] = marker

func _bill_value_for_tier(tier: int) -> int:
	if tier < 1 or tier > max_pipe_count:
		return 0
	var multiplier: float = level_value_multipliers[tier - 1]
	return maxi(1, int(round(float(base_bill_value) * multiplier)))

func _interval_for_tier(tier: int) -> float:
	if tier < 1 or tier > max_pipe_count:
		return 0.0
	return base_interval_seconds * level_interval_multipliers[tier - 1]

func _upgrade_price_for_tier(tier: int) -> int:
	if tier < 2 or tier > max_pipe_count:
		return -1
	return upgrade_prices_by_level[tier - 1]

func get_tier() -> int:
	return _tier

func get_unlocked_pipe_count() -> int:
	return _unlocked_pipe_count

func get_pending_cash() -> int:
	return _pending_cash

func get_interact_prompt() -> String:
	if _tier >= max_pipe_count:
		return "[E] Machine niveau max (%d/%d)" % [_tier, max_pipe_count]
	var next_price: int = _upgrade_price_for_tier(_tier + 1)
	var owned_money: int = 0
	if _economy != null:
		owned_money = int(_economy.get("money"))
	if owned_money >= next_price:
		return "[E] Améliorer machine — $%d (niv. %d)" % [next_price, _tier + 1]
	return "[E] Améliorer machine — $%d requis (niv. %d)" % [next_price, _tier + 1]

func try_interact() -> bool:
	return try_upgrade()

func try_upgrade() -> bool:
	if not _config_ok:
		return false
	var next_tier: int = _tier + 1
	if next_tier > max_pipe_count or _unlocked_pipe_count >= max_pipe_count:
		return false
	var upgrade_price: int = _upgrade_price_for_tier(next_tier)
	if upgrade_price < 0:
		return false
	if _economy == null:
		_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		return false
	var purchase_id: StringName = StringName("%s_%s_upgrade_l%d" % [String(item_id), instance_id, next_tier])
	var spent: bool = bool(_economy.call("try_spend_money", upgrade_price, purchase_id))
	if not spent:
		return false
	_tier = next_tier
	_unlocked_pipe_count = mini(_tier, max_pipe_count)
	_pipe_elapsed[_unlocked_pipe_count - 1] = 0.0
	var interval: float = _interval_for_tier(_tier)
	for index in range(_unlocked_pipe_count):
		_pipe_elapsed[index] = minf(_pipe_elapsed[index], interval * 0.999)
	_apply_tier_visuals()
	pipe_unlocked.emit(_unlocked_pipe_count)
	tier_changed.emit(_tier, _unlocked_pipe_count, _bill_value_for_tier(_tier), interval)
	return true

func _process(delta: float) -> void:
	if not _config_ok or delta <= 0.0:
		return
	if _tier >= 1 and _unlocked_pipe_count >= 1:
		var interval: float = _interval_for_tier(_tier)
		var bill_value: int = _bill_value_for_tier(_tier)
		for pipe_index in range(_unlocked_pipe_count):
			_pipe_elapsed[pipe_index] += delta
			var emitted_this_frame: int = 0
			while _pipe_elapsed[pipe_index] >= interval and emitted_this_frame < 3:
				if not _spawn_bill(pipe_index + 1, bill_value):
					break
				_pipe_elapsed[pipe_index] -= interval
				emitted_this_frame += 1
	_update_active_bills(delta)

func _spawn_bill(pipe_index: int, value: int) -> bool:
	if pipe_index < 1 or pipe_index > _unlocked_pipe_count:
		return false
	var marker: Marker3D = _spawn_markers[pipe_index - 1]
	if marker == null or not is_instance_valid(marker):
		return false
	if _free_bills.is_empty():
		return false
	var bill: Node3D = _free_bills.pop_back()
	if bill == null or not is_instance_valid(bill):
		return false
	var start_position: Vector3 = marker.global_position
	var end_position: Vector3 = collector_target.global_position
	bill.global_position = start_position
	bill.visible = true
	var denomination: Label3D = bill.get_node_or_null("DenominationLabel") as Label3D
	if denomination != null:
		denomination.text = "$%d" % value
	var duration: float = maxf(start_position.distance_to(end_position) / maxf(belt_speed_mps, 0.1), 0.1)
	_active_bills.append({
		"node": bill,
		"pipe_index": pipe_index,
		"value": value,
		"progress": 0.0,
		"duration": duration,
		"start": start_position,
		"end": end_position
	})
	bill_emitted.emit(pipe_index, value)
	return true

func _update_active_bills(delta: float) -> void:
	var index: int = _active_bills.size() - 1
	while index >= 0:
		var entry: Dictionary = _active_bills[index]
		var duration: float = maxf(float(entry.get("duration", 0.1)), 0.1)
		var progress: float = float(entry.get("progress", 0.0)) + delta / duration
		if progress >= 1.0:
			_collect_active_bill_at(index)
		else:
			entry["progress"] = progress
			_active_bills[index] = entry
			var node: Node3D = entry.get("node") as Node3D
			if node != null and is_instance_valid(node):
				var start_position: Vector3 = entry.get("start", Vector3.ZERO)
				var end_position: Vector3 = entry.get("end", Vector3.ZERO)
				node.global_position = start_position.lerp(end_position, progress)
		index -= 1

func _collect_active_bill_at(index: int) -> void:
	if index < 0 or index >= _active_bills.size():
		return
	var entry: Dictionary = _active_bills[index]
	_active_bills.remove_at(index)
	var node: Node3D = entry.get("node") as Node3D
	if node != null and is_instance_valid(node):
		node.visible = false
		_free_bills.append(node)
	var value: int = int(entry.get("value", 0))
	var pipe_index: int = int(entry.get("pipe_index", 1))
	if value <= 0:
		return
	# Le collecteur crédite uniquement pending_cash, jamais money.
	_pending_cash += value
	bill_collected.emit(pipe_index, value, _pending_cash)
	pending_cash_changed.emit(_pending_cash)
	_refresh_pending_cash_display()

func _release_all_active_bills() -> void:
	for entry in _active_bills:
		var node: Node3D = entry.get("node") as Node3D
		if node != null and is_instance_valid(node):
			node.visible = false
			_free_bills.append(node)
	_active_bills.clear()

func _on_claim_pad_body_entered(body: Node3D) -> void:
	if body == null or not body.is_in_group("player"):
		return
	claim_pending_cash(body)

func claim_pending_cash(player: Node3D) -> bool:
	if _claim_locked:
		return false
	if player == null or not is_instance_valid(player) or not player.is_in_group("player"):
		claim_rejected.emit(&"invalid_claimant")
		return false
	if _pending_cash <= 0:
		claim_rejected.emit(&"nothing_to_claim")
		return false
	if _economy == null:
		_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		claim_rejected.emit(&"economy_unavailable")
		return false
	_claim_locked = true
	var claimed_amount: int = _pending_cash
	_pending_cash = 0
	_refresh_pending_cash_display()
	_economy.call("add_money", claimed_amount, &"cash_machine_claim_pad")
	var money_total: int = int(_economy.get("money"))
	pending_cash_changed.emit(0)
	pending_cash_claimed.emit(claimed_amount, money_total)
	_claim_locked = false
	return true

func _refresh_pending_cash_display() -> void:
	if pending_cash_label != null and is_instance_valid(pending_cash_label):
		pending_cash_label.text = "À récupérer : $%d" % _pending_cash

func get_save_state() -> Dictionary:
	var pending_snapshot: int = _pending_cash
	for entry in _active_bills:
		pending_snapshot += maxi(0, int(entry.get("value", 0)))
	var active_elapsed: Array[float] = []
	for index in range(_unlocked_pipe_count):
		if index < _pipe_elapsed.size():
			active_elapsed.append(_pipe_elapsed[index])
	return {
		"instance_id": instance_id,
		"item_id": String(item_id),
		"tier": _tier,
		"upgrade_level": _tier,
		"unlocked_pipe_count": _unlocked_pipe_count,
		"pending_cash": pending_snapshot,
		"pipe_elapsed_seconds": active_elapsed
	}

func restore_save_state(saved_state: Dictionary) -> bool:
	if saved_state.is_empty():
		return false
	var tier_value: Variant = saved_state.get("tier", saved_state.get("upgrade_level", null))
	var pipes_value: Variant = saved_state.get("unlocked_pipe_count", null)
	var pending_value: Variant = saved_state.get("pending_cash", null)
	if not _is_integer_like(tier_value) or not _is_integer_like(pipes_value) or not _is_integer_like(pending_value):
		push_warning("Invalid saved cash-circuit state types; keeping current state")
		return false
	var saved_tier: int = int(tier_value)
	var saved_pipes: int = int(pipes_value)
	var saved_pending: int = int(pending_value)
	if (
		saved_tier < 1
		or saved_tier > max_pipe_count
		or saved_pipes < 1
		or saved_pipes > max_pipe_count
		or saved_pipes > saved_tier
		or saved_pending < 0
	):
		push_warning("Invalid saved cash-circuit ranges; keeping current state")
		return false

	_release_all_active_bills()
	_tier = saved_tier
	_unlocked_pipe_count = saved_pipes
	_pending_cash = saved_pending
	for index in range(max_pipe_count):
		_pipe_elapsed[index] = 0.0
	var elapsed_value: Variant = saved_state.get("pipe_elapsed_seconds", [])
	if typeof(elapsed_value) == TYPE_ARRAY and (elapsed_value as Array).size() == saved_pipes:
		var elapsed_array: Array = elapsed_value as Array
		var interval: float = _interval_for_tier(saved_tier)
		var valid_elapsed: bool = true
		var restored_elapsed: Array[float] = []
		for index in range(saved_pipes):
			var elapsed_item: Variant = elapsed_array[index]
			if not _is_number(elapsed_item):
				valid_elapsed = false
				break
			var elapsed: float = float(elapsed_item)
			if elapsed < 0.0 or elapsed >= interval:
				valid_elapsed = false
				break
			restored_elapsed.append(elapsed)
		if valid_elapsed:
			for index in range(saved_pipes):
				_pipe_elapsed[index] = restored_elapsed[index]
	_apply_tier_visuals()
	_refresh_pending_cash_display()
	tier_changed.emit(_tier, _unlocked_pipe_count, _bill_value_for_tier(_tier), _interval_for_tier(_tier))
	pending_cash_changed.emit(_pending_cash)
	return true

func _is_number(value: Variant) -> bool:
	return typeof(value) == TYPE_INT or typeof(value) == TYPE_FLOAT

func _is_integer_like(value: Variant) -> bool:
	if typeof(value) == TYPE_INT:
		return true
	if typeof(value) == TYPE_FLOAT:
		var number: float = float(value)
		return is_finite(number) and absf(number - roundf(number)) <= 0.000001
	return false
