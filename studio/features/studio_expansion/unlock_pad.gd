class_name UnlockPad
extends Area3D

signal purchase_completed(unlock_id: StringName, cost: int)
signal purchase_rejected(unlock_id: StringName, reason: StringName)
signal prompt_changed(text: String)

@export var pad_id: StringName = &""
@export var unlock_id: StringName = &""
@export_range(0, 1000000000, 1) var cost_money: int = 0
@export var label_text: String = "Débloquer"
@export var target_paths: PackedStringArray = PackedStringArray()
@export var purchase_on_player_enter: bool = true
@export var one_time_unlock: bool = true

@onready var pad_label: Label3D = get_node_or_null("PadLabel") as Label3D
@onready var pad_shape: CollisionShape3D = get_node_or_null("CollisionShape3D") as CollisionShape3D

var _economy: Node
var _unlocked: bool = false
var _targets: Array[Node3D] = []
var _buy_locked: bool = false
var _available: bool = true

func _ready() -> void:
	add_to_group("unlock_pad")
	_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		push_error("UnlockPad requires the EconomyService autoload")
	_resolve_targets()
	_set_targets_visible(_unlocked)
	_refresh_label()
	body_entered.connect(_on_body_entered)
	body_exited.connect(_on_body_exited)
	_apply_pad_visibility()

# Un pad one-time disparaît (visibilité + collision + interaction) une fois réclamé.
# Les layers 32768/mask 2 ne sont jamais altérés : seule la shape est désactivée.
func _apply_pad_visibility() -> void:
	var active: bool = _available and not (_unlocked and one_time_unlock)
	visible = active
	set_deferred("monitoring", active)
	if pad_shape != null and is_instance_valid(pad_shape):
		pad_shape.set_deferred("disabled", not active)

func set_available(available: bool) -> void:
	_available = available
	_apply_pad_visibility()

func is_pad_visible() -> bool:
	return visible

func is_pad_collision_enabled() -> bool:
	return pad_shape != null and is_instance_valid(pad_shape) and not pad_shape.disabled

func _resolve_targets() -> void:
	_targets.clear()
	for path_text: String in target_paths:
		if path_text.is_empty():
			continue
		var node: Node3D = get_node_or_null(NodePath(path_text)) as Node3D
		if node == null:
			push_warning("UnlockPad %s could not resolve target '%s'" % [String(unlock_id), path_text])
			continue
		_targets.append(node)

func _set_targets_visible(visible_state: bool) -> void:
	for target: Node3D in _targets:
		if target != null and is_instance_valid(target):
			target.visible = visible_state

func _refresh_label() -> void:
	if pad_label == null or not is_instance_valid(pad_label):
		return
	if _unlocked:
		pad_label.text = "Débloqué : %s" % label_text
	else:
		pad_label.text = "%s — $%d" % [label_text, cost_money]

func get_unlock_id() -> StringName:
	return unlock_id

func get_pad_id() -> StringName:
	return pad_id

func get_cost_money() -> int:
	return cost_money

func is_unlocked() -> bool:
	return _unlocked

func get_interact_prompt() -> String:
	if _unlocked:
		return ""
	return "[E] %s — $%d" % [label_text, cost_money]

func try_interact() -> bool:
	if _unlocked:
		return false
	return try_purchase()

func try_purchase() -> bool:
	if _unlocked or _buy_locked:
		return false
	if _economy == null:
		_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		purchase_rejected.emit(unlock_id, &"economy_unavailable")
		return false
	_buy_locked = true
	if cost_money > 0:
		var reason: StringName = StringName("studio_expansion_%s" % String(unlock_id))
		var spent: bool = bool(_economy.call("try_spend_money", cost_money, reason))
		if not spent:
			_buy_locked = false
			purchase_rejected.emit(unlock_id, &"not_enough_money")
			prompt_changed.emit("Fonds insuffisants : $%d requis" % cost_money)
			return false
	_unlocked = true
	_set_targets_visible(true)
	_refresh_label()
	_apply_pad_visibility()
	_buy_locked = false
	purchase_completed.emit(unlock_id, cost_money)
	prompt_changed.emit("Débloqué : %s" % label_text)
	return true

func restore_unlocked(saved_unlocked: bool) -> void:
	_unlocked = saved_unlocked
	_set_targets_visible(_unlocked)
	_refresh_label()
	_apply_pad_visibility()

func _on_body_entered(body: Node3D) -> void:
	if body == null or not body.is_in_group("player"):
		return
	if _unlocked or not _available:
		return
	if purchase_on_player_enter:
		try_purchase()
	else:
		prompt_changed.emit(get_interact_prompt())

func _on_body_exited(body: Node3D) -> void:
	if body != null and body.is_in_group("player"):
		prompt_changed.emit("")
