class_name Main
extends Node3D

enum StudioState {
	S0_SPAWN_CLAIM = 0,
	S1_SHELL_AND_BOX = 1,
	S2_CORE_LOOP = 2,
	S3_EXPANSIONS = 3,
}

const SAVE_SLOT: String = "default"
const TROPHY_TIER_IDS: Array[StringName] = [&"10k", &"100k", &"1m", &"10m", &"50m", &"100m"]
const CLAIM_SUCCESS_TOAST: String = "Vous avez obtenu votre studio."

const LEGACY_VISUALS_TO_HIDE: Array[String] = [
	"CashCircuit/Base/BodyMesh",
	"CashCircuit/Belt",
	"CashCircuit/Collector/FunnelMesh",
	"CashCircuit/ReservoirMesh",
	"CashCircuit/DisplayPanel",
	"CashCircuit/ClaimPad/PadMesh",
	"CentralCashBox1D/Body/BodyMesh",
	"CentralCashBox1D/Body/Button",
	"CreatorPC/Body/Desk",
	"CreatorPC/Body/Monitor",
	"CreatorPC/Body/Stand",
]

@onready var player: Node3D = %Player3D
@onready var creator_pc: Node3D = %CreatorPC
@onready var hud: CanvasLayer = $HudMain
@onready var claim_pad: Area3D = %ClaimPad
@onready var pc_controller: Node = %CreatorPC.get_node("PCSessionController")
@onready var cash_circuit: Node3D = %CashCircuit
@onready var central_cash_box: Node3D = %CentralCashBox1D
@onready var cash_upgrade_label: Label3D = $CashCircuit/UpgradeLabel
@onready var trophy_service: Node = %TrophyMilestoneService
@onready var trophy_pedestals: Node3D = %TrophyPedestals
@onready var state_s0: Node3D = %StateS0
@onready var state_s1: Node3D = %StateS1
@onready var state_s2: Node3D = %StateS2
@onready var state_s3: Node3D = %StateS3
@onready var legacy_expansion_npc: Node3D = $ExpansionNpc
@onready var unlock_pad_decor: Area3D = %UnlockPadDecor
@onready var unlock_pad_security: Area3D = %UnlockPadSecurity
@onready var unlock_pad_npc: Area3D = %UnlockPadNpc
@onready var unlock_pad_vehicle: Area3D = %UnlockPadVehicle

var _economy: Node
var _save: Node
var _studio_claimed: bool = false
var _unlock_pads: Array[Node] = []
var _studio_state: int = StudioState.S0_SPAWN_CLAIM
var _body_layers: Dictionary = {}

func _ready() -> void:
	_economy = get_node("/root/EconomyService")
	_save = get_node("/root/SaveService")
	_cache_unlock_pads()
	_register_trophy_pedestals()
	_prepare_state_visuals()
	# Restauration complète avant d'activer le HUD / d'émettre les signaux UI initiaux.
	_restore_profile()
	_apply_studio_state(_derive_state_from_profile())
	hud.call("activate", pc_controller)
	player.connect(&"focus_changed", _on_player_focus_changed)
	player.connect(&"interact_requested", _on_player_interact_requested)
	hud.connect(&"mode_selected", _on_mode_selected)
	hud.connect(&"cancel_requested", _on_cancel_requested)
	claim_pad.body_entered.connect(_on_claim_pad_body_entered)
	claim_pad.body_exited.connect(_on_claim_pad_body_exited)
	pc_controller.connect(&"publication_ready", _on_publication_ready)
	cash_circuit.connect(&"tier_changed", _on_cash_tier_changed)
	cash_circuit.connect(&"pending_cash_changed", _on_cash_pending_changed)
	cash_circuit.connect(&"pending_cash_claimed", _on_cash_pending_claimed)
	_economy.connect(&"money_changed", _on_money_changed)
	trophy_service.connect(&"trophy_unlocked", _on_trophy_unlocked)
	for pad: Node in _unlock_pads:
		pad.connect(&"purchase_completed", _on_unlock_purchase_completed)
		pad.connect(&"purchase_rejected", _on_unlock_purchase_rejected)
		pad.connect(&"prompt_changed", _on_unlock_prompt_changed)

func _cache_unlock_pads() -> void:
	_unlock_pads.clear()
	_unlock_pads.append(unlock_pad_decor)
	_unlock_pads.append(unlock_pad_security)
	_unlock_pads.append(unlock_pad_npc)
	_unlock_pads.append(unlock_pad_vehicle)

func _register_trophy_pedestals() -> void:
	for tier_id: StringName in TROPHY_TIER_IDS:
		var node_name: String = "Trophy_%s" % String(tier_id)
		var pedestal: Node3D = trophy_pedestals.get_node_or_null(NodePath(node_name)) as Node3D
		if pedestal == null:
			push_warning("Main could not find trophy pedestal %s" % node_name)
			continue
		trophy_service.call("register_activation_node", tier_id, pedestal)

# La coque/bloc/circuit v0.1 est remplacée visuellement par les GLB d'état S0-S3.
# Les noeuds de gameplay, collisions et labels diégétiques restent actifs.
func _prepare_state_visuals() -> void:
	for path_text: String in LEGACY_VISUALS_TO_HIDE:
		var node: Node3D = get_node_or_null(NodePath(path_text)) as Node3D
		if node != null:
			node.visible = false
	var cash_base: StaticBody3D = get_node_or_null("CashCircuit/Base") as StaticBody3D
	_remember_body_layer(cash_base)
	var pc_body: StaticBody3D = get_node_or_null("CreatorPC/Body") as StaticBody3D
	_remember_body_layer(pc_body)
	cash_upgrade_label.text = "Amélioration niveau %d" % maxi(1, int(cash_circuit.call("get_tier")))

func _remember_body_layer(body: StaticBody3D) -> void:
	if body != null and not _body_layers.has(body):
		_body_layers[body] = body.collision_layer

func _set_body_active(body: StaticBody3D, active: bool) -> void:
	if body == null:
		return
	if not _body_layers.has(body):
		_body_layers[body] = body.collision_layer
	body.collision_layer = int(_body_layers[body]) if active else 0

# Désactive la collision sans jamais modifier collision_layer/collision_mask de l'Area.
func _set_area_collision(area: Area3D, active: bool) -> void:
	if area == null:
		return
	area.set_deferred("monitoring", active)
	for child: Node in area.get_children():
		if child is CollisionShape3D:
			(child as CollisionShape3D).set_deferred("disabled", not active)

func _set_area_active(area: Area3D, active: bool, toggle_visibility: bool = true) -> void:
	if area == null:
		return
	if toggle_visibility:
		area.visible = active
	_set_area_collision(area, active)

func _apply_studio_state(state: int) -> void:
	_studio_state = clampi(state, StudioState.S0_SPAWN_CLAIM, StudioState.S3_EXPANSIONS)
	var show_shell: bool = _studio_state >= StudioState.S1_SHELL_AND_BOX
	var show_core: bool = _studio_state >= StudioState.S2_CORE_LOOP
	var show_expansions: bool = _studio_state >= StudioState.S3_EXPANSIONS
	state_s0.visible = _studio_state == StudioState.S0_SPAWN_CLAIM
	state_s1.visible = show_shell
	state_s2.visible = show_core
	state_s3.visible = show_expansions
	# Claim pad = entrée one-time : visible + collision uniquement en S0.
	_set_area_active(claim_pad, not show_shell)
	central_cash_box.call("set_active", show_shell)
	_set_cash_circuit_active(show_core)
	_set_creator_pc_active(show_core)
	for pad: Node in _unlock_pads:
		pad.call("set_available", show_core)
	cash_upgrade_label.text = "Amélioration niveau %d" % maxi(1, int(cash_circuit.call("get_tier")))
	_apply_expansion_visibility()

func _set_cash_circuit_active(active: bool) -> void:
	cash_circuit.visible = active
	cash_circuit.set_process(active)
	_set_body_active(cash_circuit.get_node_or_null("Base") as StaticBody3D, active)
	var circuit_claim_pad: Area3D = cash_circuit.get_node_or_null("ClaimPad") as Area3D
	_set_area_collision(circuit_claim_pad, active)

func _set_creator_pc_active(active: bool) -> void:
	creator_pc.visible = active
	_set_body_active(creator_pc.get_node_or_null("Body") as StaticBody3D, active)

func _apply_expansion_visibility() -> void:
	var unlocked: Dictionary = {
		"decor": bool(unlock_pad_decor.call("is_unlocked")),
		"security": bool(unlock_pad_security.call("is_unlocked")),
		"npc": bool(unlock_pad_npc.call("is_unlocked")),
		"vehicle": bool(unlock_pad_vehicle.call("is_unlocked")),
	}
	var s3_model: Node = state_s3.get_node_or_null("Model")
	if s3_model != null:
		for child: Node in s3_model.get_children():
			if child is Node3D:
				(child as Node3D).visible = _is_s3_child_visible(str(child.name), unlocked)
	if legacy_expansion_npc != null:
		legacy_expansion_npc.visible = bool(unlocked["npc"])

func _is_s3_child_visible(node_name: String, unlocked: Dictionary) -> bool:
	var key: String = node_name.to_lower()
	if key.contains("alarm_panel") or key.contains("reinforced_studio_door") or key.contains("security_camera"):
		return bool(unlocked["security"])
	if key.contains("car_display_pad") or key.contains("compact_creator_car") or key.contains("empire_sports_car"):
		return bool(unlocked["vehicle"])
	if key.contains("studio_plant") or key.contains("s3_trophy_wall") or key.contains("s3_tshelf") or key.contains("sm_trophy_"):
		return bool(unlocked["decor"])
	if key.begins_with("col"):
		return false
	return bool(unlocked["decor"]) or bool(unlocked["security"]) or bool(unlocked["npc"]) or bool(unlocked["vehicle"])

func get_studio_state() -> int:
	return _studio_state

func _derive_state_from_profile() -> int:
	for pad: Node in _unlock_pads:
		if bool(pad.call("is_unlocked")):
			return StudioState.S3_EXPANSIONS
	if not _studio_claimed:
		return StudioState.S0_SPAWN_CLAIM
	var subscribers: int = int(_economy.get("subscribers"))
	var tier: int = int(cash_circuit.call("get_tier"))
	if subscribers > 0 or tier > 1:
		return StudioState.S2_CORE_LOOP
	return StudioState.S1_SHELL_AND_BOX

func _restore_profile() -> void:
	var saved: Dictionary = _save.call("load_profile", SAVE_SLOT) as Dictionary
	if saved.is_empty():
		_restore_unlock_pads({})
		trophy_service.call("restore_state", {}, int(_economy.get("subscribers")))
		return
	var player_data: Dictionary = saved.get("player", {}) as Dictionary
	_economy.call(
		"restore_from_save_once",
		int(player_data.get("money", 0)),
		int(player_data.get("subscribers", 0))
	)
	var studio_state: Dictionary = saved.get("studio", {}) as Dictionary
	_studio_claimed = bool(studio_state.get("claimed", false))
	var progression_state: Dictionary = saved.get("progression", {}) as Dictionary
	_restore_unlock_pads(progression_state)
	trophy_service.call(
		"restore_state",
		progression_state,
		int(player_data.get("subscribers", 0))
	)
	var pc_session_state: Dictionary = saved.get("pc_session", {}) as Dictionary
	if not pc_session_state.is_empty():
		pc_controller.call("restore_save_state", pc_session_state)
	var saved_machines: Array = saved.get("machines", []) as Array
	var wanted_instance_id: String = str(cash_circuit.get("instance_id"))
	for machine_entry: Variant in saved_machines:
		if typeof(machine_entry) != TYPE_DICTIONARY:
			continue
		var machine_state: Dictionary = machine_entry as Dictionary
		if str(machine_state.get("instance_id", "")) == wanted_instance_id:
			cash_circuit.call("restore_save_state", machine_state)
			break

func _restore_unlock_pads(progression_state: Dictionary) -> void:
	var unlocked_ids: Array[StringName] = _read_id_array(progression_state.get("unlocked_ids", []))
	for pad: Node in _unlock_pads:
		var unlock_id: StringName = StringName(str(pad.call("get_unlock_id")))
		pad.call("restore_unlocked", unlocked_ids.has(unlock_id))

func _read_id_array(value: Variant) -> Array[StringName]:
	var ids: Array[StringName] = []
	if typeof(value) != TYPE_ARRAY:
		return ids
	for entry: Variant in value as Array:
		if typeof(entry) != TYPE_STRING:
			continue
		var id_text: String = str(entry)
		if id_text.is_empty():
			continue
		var id: StringName = StringName(id_text)
		if not ids.has(id):
			ids.append(id)
	return ids

func _collect_unlocked_ids_for_save() -> Array[String]:
	var ids: Array[String] = []
	for pad: Node in _unlock_pads:
		if not bool(pad.call("is_unlocked")):
			continue
		var id_text: String = str(pad.call("get_unlock_id"))
		if not id_text.is_empty() and not ids.has(id_text):
			ids.append(id_text)
	return ids

func _collect_trophy_ids_for_save() -> Array[String]:
	var ids: Array[String] = []
	var unlocked: Array = trophy_service.call("get_unlocked_trophy_ids") as Array
	for entry: Variant in unlocked:
		var id_text: String = str(entry)
		if not id_text.is_empty() and not ids.has(id_text):
			ids.append(id_text)
	return ids

func _save_profile() -> void:
	var studio_state: Dictionary = {
		"claimed": _studio_claimed,
		"studio_id": "studio_01",
		"owned_item_ids": ["creator_pc"]
	}
	var progression_state: Dictionary = {
		"unlocked_ids": _collect_unlocked_ids_for_save(),
		"trophy_ids": _collect_trophy_ids_for_save()
	}
	var machine_state: Array[Dictionary] = []
	var circuit_state: Dictionary = cash_circuit.call("get_save_state") as Dictionary
	if not circuit_state.is_empty():
		machine_state.append(circuit_state)
	_save.call(
		"save_profile",
		SAVE_SLOT,
		studio_state,
		progression_state,
		machine_state,
		pc_controller.call("get_save_state")
	)

func _on_player_focus_changed(_target: Node3D, prompt: String) -> void:
	hud.call("set_prompt", prompt)

func _on_player_interact_requested(target: Node3D) -> void:
	if target == null:
		return
	if target.is_in_group("claim_pad"):
		_claim_pad()

func _claim_pad() -> void:
	if _studio_claimed:
		return
	_studio_claimed = true
	if _studio_state < StudioState.S1_SHELL_AND_BOX:
		_apply_studio_state(StudioState.S1_SHELL_AND_BOX)
	hud.call("set_prompt", "")
	hud.call("show_toast", CLAIM_SUCCESS_TOAST)
	_save_profile()

func _on_claim_pad_body_entered(body: Node3D) -> void:
	if _studio_claimed:
		return
	if body.is_in_group("player") and player.call("get_current_target") == null:
		hud.call("set_prompt", "[E] Claim pad studio — réclamer le studio")

func _on_claim_pad_body_exited(body: Node3D) -> void:
	if body.is_in_group("player") and player.call("get_current_target") == null:
		hud.call("set_prompt", "")

func _on_mode_selected(mode_id: StringName) -> void:
	if mode_id == &"LIVE":
		pc_controller.call("choose_mode", 0)
	elif mode_id == &"VIDEO":
		pc_controller.call("choose_mode", 1)
	else:
		pc_controller.call("cancel_session", &"invalid_mode")

func _on_cancel_requested() -> void:
	pc_controller.call("cancel_session", &"player_cancel")

func _on_publication_ready(
	_session_id: String,
	_mode_id: StringName,
	_views: int,
	_money_gain: int,
	_subscribers_gain: int
) -> void:
	# Sauvegarde immédiate : payout_committed=true empêche tout double crédit au reload.
	if _studio_state < StudioState.S2_CORE_LOOP:
		_apply_studio_state(StudioState.S2_CORE_LOOP)
	_save_profile()

func _on_money_changed(_current: int, _delta: int, _reason: StringName) -> void:
	_save_profile()

func _on_cash_tier_changed(
	tier: int,
	_unlocked_pipe_count: int,
	_bill_value: int,
	_interval_seconds: float
) -> void:
	cash_upgrade_label.text = "Amélioration niveau %d" % maxi(1, tier)
	if tier >= 2 and _studio_state < StudioState.S2_CORE_LOOP:
		_apply_studio_state(StudioState.S2_CORE_LOOP)
	_save_profile()

func _on_cash_pending_changed(_pending_cash: int) -> void:
	_save_profile()

func _on_cash_pending_claimed(amount: int, _money_total: int) -> void:
	hud.call("flash_prompt", "Cash récupéré : +$%d" % amount)
	_save_profile()

func _on_trophy_unlocked(tier_id: StringName) -> void:
	hud.call("flash_prompt", "Trophée débloqué : %s abonnés" % String(tier_id).to_upper())
	_save_profile()

func _on_unlock_purchase_completed(unlock_id: StringName, cost: int) -> void:
	_apply_studio_state(StudioState.S3_EXPANSIONS)
	hud.call("flash_prompt", "Débloqué : %s (−$%d)" % [String(unlock_id), cost])
	_save_profile()

func _on_unlock_purchase_rejected(unlock_id: StringName, reason: StringName) -> void:
	if reason == &"not_enough_money":
		hud.call("show_toast", "Fonds insuffisants pour %s" % String(unlock_id), true)

func _on_unlock_prompt_changed(text: String) -> void:
	hud.call("set_prompt", text)
