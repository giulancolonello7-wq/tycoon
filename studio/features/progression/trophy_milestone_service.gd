class_name TrophyMilestoneService
extends Node

signal trophy_unlocked(tier_id: StringName)
signal bonus_activated(tier_id: StringName, bonus_kind: StringName, bonus_value: float)

@export var trophy_definition_paths: PackedStringArray = [
	"res://game/data/catalog/trophy_10k.tres",
	"res://game/data/catalog/trophy_100k.tres",
	"res://game/data/catalog/trophy_1m.tres",
	"res://game/data/catalog/trophy_10m.tres",
	"res://game/data/catalog/trophy_50m.tres",
	"res://game/data/catalog/trophy_100m.tres"
]

var _definitions: Array[TycoonCatalogItem] = []
var _unlocked_trophy_ids: Array[StringName] = []
var _active_bonuses: Dictionary = {}
var _activation_nodes: Dictionary = {}
var _economy: Node
var _initialized: bool = false

func _ready() -> void:
	_economy = get_node_or_null("/root/EconomyService")
	if _economy == null:
		push_error("TrophyMilestoneService requires the EconomyService autoload")
		return
	_load_definitions()
	if _definitions.is_empty():
		push_error("TrophyMilestoneService has no valid trophy definitions")
		return
	_initialized = true
	_economy.connect(&"subscribers_changed", _on_subscribers_changed)

func _load_definitions() -> void:
	_definitions.clear()
	for path_text: String in trophy_definition_paths:
		var resource: Resource = load(path_text) as Resource
		if resource == null:
			push_warning("TrophyMilestoneService could not load %s" % path_text)
			continue
		var item: TycoonCatalogItem = resource as TycoonCatalogItem
		if item == null or not item.is_valid() or not item.is_trophy():
			push_warning("TrophyMilestoneService ignored invalid trophy preset %s" % path_text)
			continue
		_definitions.append(item)
	_definitions.sort_custom(func(a: TycoonCatalogItem, b: TycoonCatalogItem) -> bool:
		return a.subscriber_threshold < b.subscriber_threshold
	)

func register_activation_node(tier_id: StringName, node: Node3D) -> void:
	if tier_id.is_empty() or node == null:
		return
	if not _activation_nodes.has(tier_id):
		_activation_nodes[tier_id] = []
	var nodes: Array = _activation_nodes[tier_id] as Array
	if not nodes.has(node):
		nodes.append(node)
	node.visible = _unlocked_trophy_ids.has(tier_id)

func _refresh_activation_nodes(tier_id: StringName) -> void:
	if not _activation_nodes.has(tier_id):
		return
	var nodes: Array = _activation_nodes[tier_id] as Array
	var should_show: bool = _unlocked_trophy_ids.has(tier_id)
	for node_value: Variant in nodes:
		var node: Node3D = node_value as Node3D
		if node != null and is_instance_valid(node):
			node.visible = should_show

func _on_subscribers_changed(current: int, gained: int, _reason: StringName) -> void:
	if not _initialized:
		return
	var previous_total: int = maxi(0, current - maxi(gained, 0))
	_grant_crossed_milestones(previous_total, current, true)

func _grant_crossed_milestones(previous_total: int, current_total: int, emit_signals: bool) -> void:
	for definition: TycoonCatalogItem in _definitions:
		if definition == null or not definition.is_valid():
			continue
		if _unlocked_trophy_ids.has(definition.tier_id):
			continue
		if previous_total < definition.subscriber_threshold and current_total >= definition.subscriber_threshold:
			_unlock_trophy(definition, emit_signals)

func _unlock_trophy(definition: TycoonCatalogItem, emit_signals: bool) -> void:
	if _unlocked_trophy_ids.has(definition.tier_id):
		return
	_unlocked_trophy_ids.append(definition.tier_id)
	var bonus_kind: StringName = definition.bonus_kind
	var bonus_value: float = maxf(0.0, definition.bonus_value)
	if bonus_kind != &"none" and bonus_value > 0.0:
		var current_bonus: float = float(_active_bonuses.get(bonus_kind, 0.0))
		_active_bonuses[bonus_kind] = current_bonus + bonus_value
	_refresh_activation_nodes(definition.tier_id)
	if emit_signals:
		trophy_unlocked.emit(definition.tier_id)
		bonus_activated.emit(definition.tier_id, bonus_kind, bonus_value)

func restore_state(progression_state: Dictionary, lifetime_subscribers: int) -> void:
	if not _initialized:
		_economy = get_node_or_null("/root/EconomyService")
		if _definitions.is_empty():
			_load_definitions()
		_initialized = not _definitions.is_empty()
	_unlocked_trophy_ids.clear()
	_active_bonuses.clear()
	var known_tier_ids: Array[StringName] = []
	for definition: TycoonCatalogItem in _definitions:
		known_tier_ids.append(definition.tier_id)
	var saved_trophy_value: Variant = progression_state.get("trophy_ids", [])
	if typeof(saved_trophy_value) == TYPE_ARRAY:
		for entry: Variant in saved_trophy_value as Array:
			if typeof(entry) != TYPE_STRING:
				continue
			var tier_id: StringName = StringName(str(entry))
			if known_tier_ids.has(tier_id) and not _unlocked_trophy_ids.has(tier_id):
				_unlocked_trophy_ids.append(tier_id)
	# Recalcule bonus et visuels pour les trophées déjà sauvegardés, sans redonner d'argent.
	for definition: TycoonCatalogItem in _definitions:
		if definition == null or not definition.is_valid():
			continue
		if not _unlocked_trophy_ids.has(definition.tier_id):
			continue
		var bonus_kind: StringName = definition.bonus_kind
		var bonus_value: float = maxf(0.0, definition.bonus_value)
		if bonus_kind != &"none" and bonus_value > 0.0:
			var current_bonus: float = float(_active_bonuses.get(bonus_kind, 0.0))
			_active_bonuses[bonus_kind] = current_bonus + bonus_value
		_refresh_activation_nodes(definition.tier_id)
	# Backfill déterministe des paliers déjà atteints (sans dépenser d'abonnés).
	_grant_crossed_milestones(0, maxi(lifetime_subscribers, 0), false)

func get_unlocked_trophy_ids() -> Array[StringName]:
	return _unlocked_trophy_ids.duplicate()

func is_trophy_unlocked(tier_id: StringName) -> bool:
	return _unlocked_trophy_ids.has(tier_id)

func get_active_bonus(bonus_kind: StringName) -> float:
	return float(_active_bonuses.get(bonus_kind, 0.0))

func get_bonus_multiplier(bonus_kind: StringName) -> float:
	return 1.0 + get_active_bonus(bonus_kind)
