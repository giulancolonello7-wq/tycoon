extends Node

const SAVE_VERSION: int = 2

signal profile_sections_loaded(
	studio_state: Dictionary,
	progression_state: Dictionary,
	machine_state: Array[Dictionary],
	pc_session_state: Dictionary
)

func save_profile(
	slot_id: String,
	studio_state: Dictionary,
	progression_state: Dictionary,
	machine_state: Array[Dictionary],
	pc_session_state: Dictionary
) -> bool:
	if not _is_valid_slot_id(slot_id):
		push_error("Invalid save slot identifier")
		return false
	var economy: Node = get_node_or_null("/root/EconomyService")
	var money_value: int = 0
	var subscribers_value: int = 0
	if economy != null:
		money_value = int(economy.get("money"))
		subscribers_value = int(economy.get("subscribers"))
	var progression_payload: Dictionary = progression_state.duplicate(true)
	# Compatibilité : les appelants plus anciens peuvent omettre les listes de progression.
	if not progression_payload.has("unlocked_ids"):
		progression_payload["unlocked_ids"] = []
	if not progression_payload.has("trophy_ids"):
		progression_payload["trophy_ids"] = []
	var payload: Dictionary = {
		"save_version": SAVE_VERSION,
		"player": {
			"money": money_value,
			"subscribers": subscribers_value
		},
		"studio": studio_state.duplicate(true),
		"progression": progression_payload,
		"machines": machine_state.duplicate(true),
		"pc_session": pc_session_state.duplicate(true)
	}
	if not _is_valid_save_payload(payload):
		push_error("Refusing to save invalid profile data")
		return false

	var relative_path: String = "user://saves/profile_%s.json" % slot_id
	var absolute_path: String = ProjectSettings.globalize_path(relative_path)
	var temporary_path: String = absolute_path + ".tmp"
	var backup_path: String = absolute_path + ".bak"
	var directory_error: Error = DirAccess.make_dir_recursive_absolute(absolute_path.get_base_dir())
	if directory_error != OK and directory_error != ERR_ALREADY_EXISTS:
		push_error("Could not create save directory")
		return false

	var file: FileAccess = FileAccess.open(temporary_path, FileAccess.WRITE)
	if file == null:
		push_error("Could not open temporary save file")
		return false
	file.store_string(JSON.stringify(payload, "  "))
	file.flush()
	var write_error: Error = file.get_error()
	file.close()
	if write_error != OK:
		push_error("Could not write profile save")
		return false

	if FileAccess.file_exists(absolute_path):
		DirAccess.copy_absolute(absolute_path, backup_path)
	var rename_error: Error = DirAccess.rename_absolute(temporary_path, absolute_path)
	if rename_error != OK:
		push_error("Could not replace profile save atomically")
		return false
	return true

func load_profile(slot_id: String) -> Dictionary:
	if not _is_valid_slot_id(slot_id):
		return {}
	var relative_path: String = "user://saves/profile_%s.json" % slot_id
	var payload: Dictionary = _read_valid_payload(relative_path)
	if payload.is_empty():
		var backup_relative_path: String = relative_path + ".bak"
		payload = _read_valid_payload(backup_relative_path)
		if payload.is_empty():
			return {}
		push_warning("Primary profile save missing or invalid; restored backup for slot %s" % slot_id)
		var restore_error: Error = DirAccess.copy_absolute(
			ProjectSettings.globalize_path(backup_relative_path),
			ProjectSettings.globalize_path(relative_path)
		)
		if restore_error != OK:
			push_warning("Could not copy backup save back to primary path")
	var progression_state: Dictionary = (payload.get("progression", {}) as Dictionary).duplicate(true)
	if not progression_state.has("unlocked_ids"):
		progression_state["unlocked_ids"] = []
	if not progression_state.has("trophy_ids"):
		progression_state["trophy_ids"] = []
	payload["progression"] = progression_state
	var pc_session_state: Dictionary = payload.get("pc_session", {}) as Dictionary
	var machine_state: Array[Dictionary] = []
	for entry: Variant in payload.get("machines", []) as Array:
		if typeof(entry) == TYPE_DICTIONARY:
			machine_state.append(entry as Dictionary)
	profile_sections_loaded.emit(
		payload.get("studio", {}) as Dictionary,
		progression_state,
		machine_state,
		pc_session_state
	)
	return payload

func _read_valid_payload(relative_path: String) -> Dictionary:
	if not FileAccess.file_exists(relative_path):
		return {}
	var file: FileAccess = FileAccess.open(relative_path, FileAccess.READ)
	if file == null:
		return {}
	var parsed: Variant = JSON.parse_string(file.get_as_text())
	file.close()
	if typeof(parsed) != TYPE_DICTIONARY:
		push_warning("Ignoring corrupt profile save: %s" % relative_path)
		return {}
	var payload: Dictionary = parsed as Dictionary
	if not _is_valid_save_payload(payload):
		push_warning("Ignoring invalid profile save: %s" % relative_path)
		return {}
	return payload

func _is_int_like(value: Variant) -> bool:
	if typeof(value) == TYPE_INT:
		return true
	if typeof(value) == TYPE_FLOAT:
		var number: float = float(value)
		return is_finite(number) and absf(number - roundf(number)) <= 0.000001
	return false

func _is_valid_machine_entry(entry: Dictionary) -> bool:
	var instance_id_value: Variant = entry.get("instance_id", null)
	var item_id_value: Variant = entry.get("item_id", null)
	if typeof(instance_id_value) != TYPE_STRING or str(instance_id_value).is_empty():
		return false
	if typeof(item_id_value) != TYPE_STRING or str(item_id_value).is_empty():
		return false
	var tier_value: Variant = entry.get("tier", entry.get("upgrade_level", null))
	var unlocked_value: Variant = entry.get("unlocked_pipe_count", null)
	var pending_value: Variant = entry.get("pending_cash", null)
	if not _is_int_like(tier_value) or not _is_int_like(unlocked_value) or not _is_int_like(pending_value):
		return false
	var tier: int = int(tier_value)
	var unlocked: int = int(unlocked_value)
	var pending: int = int(pending_value)
	if tier < 1 or tier > 5 or unlocked < 1 or unlocked > 5 or unlocked > tier or pending < 0:
		return false
	if entry.has("pipe_elapsed_seconds"):
		var elapsed_value: Variant = entry.get("pipe_elapsed_seconds")
		if typeof(elapsed_value) != TYPE_ARRAY:
			return false
		var elapsed_array: Array = elapsed_value as Array
		if elapsed_array.size() != unlocked:
			return false
		for elapsed_item: Variant in elapsed_array:
			if typeof(elapsed_item) != TYPE_INT and typeof(elapsed_item) != TYPE_FLOAT:
				return false
			var elapsed: float = float(elapsed_item)
			if not is_finite(elapsed) or elapsed < 0.0:
				return false
	return true

func _is_valid_id_array(value: Variant) -> bool:
	if typeof(value) != TYPE_ARRAY:
		return false
	for entry: Variant in value as Array:
		if typeof(entry) != TYPE_STRING:
			return false
		var id_text: String = str(entry)
		if id_text.is_empty() or id_text.length() > 64:
			return false
	return true

func _is_valid_slot_id(slot_id: String) -> bool:
	if slot_id.is_empty() or slot_id.length() > 64:
		return false
	for character: String in slot_id:
		if not (
			(character >= "a" and character <= "z")
			or (character >= "0" and character <= "9")
			or character == "_"
			or character == "-"
		):
			return false
	return true

func _is_valid_save_payload(payload: Dictionary) -> bool:
	if int(payload.get("save_version", 0)) != SAVE_VERSION:
		return false
	var player: Variant = payload.get("player")
	if typeof(player) != TYPE_DICTIONARY:
		return false
	var player_data: Dictionary = player as Dictionary
	if typeof(player_data.get("money")) not in [TYPE_INT, TYPE_FLOAT]:
		return false
	if typeof(player_data.get("subscribers")) not in [TYPE_INT, TYPE_FLOAT]:
		return false
	if float(player_data.get("money", -1)) < 0.0 or float(player_data.get("subscribers", -1)) < 0.0:
		return false
	for section: String in ["studio", "progression", "pc_session"]:
		if typeof(payload.get(section)) != TYPE_DICTIONARY:
			return false
	var progression: Dictionary = payload.get("progression", {}) as Dictionary
	# Les anciennes sauvegardes sans listes restent valides ; si présentes, le schéma est strict.
	if progression.has("unlocked_ids") and not _is_valid_id_array(progression.get("unlocked_ids")):
		return false
	if progression.has("trophy_ids") and not _is_valid_id_array(progression.get("trophy_ids")):
		return false
	if typeof(payload.get("machines")) != TYPE_ARRAY:
		return false
	var machines_array: Array = payload.get("machines", []) as Array
	for machine_entry: Variant in machines_array:
		if typeof(machine_entry) != TYPE_DICTIONARY:
			return false
		if not _is_valid_machine_entry(machine_entry as Dictionary):
			return false
	var pc_session: Dictionary = payload.get("pc_session", {}) as Dictionary
	if typeof(pc_session.get("session_id", "")) != TYPE_STRING:
		return false
	if typeof(pc_session.get("payout_committed", false)) != TYPE_BOOL:
		return false
	return true
