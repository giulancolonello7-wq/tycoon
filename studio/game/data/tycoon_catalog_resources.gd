class_name TycoonCatalogItem
extends Resource

const VALID_CATEGORIES: Array[String] = ["trophy", "decor", "security", "npc", "vehicle_pad"]

@export var item_id: StringName = &""
@export var tier_id: StringName = &""
@export var display_name: String = ""
@export_enum("trophy", "decor", "security", "npc", "vehicle_pad") var category: String = "decor"
@export_range(0, 1000000000, 1) var cost_money: int = 0
@export_range(0, 1000000000, 1) var subscriber_threshold: int = 0
@export var npc_id: StringName = &""
@export var bonus_kind: StringName = &"none"
@export_range(0.0, 100.0, 0.01) var bonus_value: float = 0.0
@export_multiline var description: String = ""

func is_valid() -> bool:
	if item_id.is_empty() or display_name.is_empty():
		return false
	if category not in VALID_CATEGORIES:
		return false
	if cost_money < 0 or subscriber_threshold < 0 or bonus_value < 0.0:
		return false
	if category == "trophy":
		if tier_id.is_empty() or subscriber_threshold <= 0 or cost_money != 0:
			return false
	return true

func is_trophy() -> bool:
	return category == "trophy"

func is_decor() -> bool:
	return category == "decor"

func is_security() -> bool:
	return category == "security"

func is_npc() -> bool:
	return category == "npc"

func is_vehicle_pad() -> bool:
	return category == "vehicle_pad"
