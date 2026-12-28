extends Node

signal money_changed(current: int, delta: int, reason: StringName)
signal subscribers_changed(current: int, gained: int, reason: StringName)
signal profile_restored(money: int, subscribers: int)

var _money: int = 0
var _subscribers: int = 0
var _profile_restored: bool = false

var money: int:
	get:
		return _money

var subscribers: int:
	get:
		return _subscribers

func add_money(amount: int, reason: StringName) -> void:
	if amount < 0:
		push_error("add_money does not accept a negative amount")
		return
	if amount == 0:
		return
	_money += amount
	money_changed.emit(_money, amount, reason)

func try_spend_money(amount: int, reason: StringName) -> bool:
	if amount < 0:
		push_error("try_spend_money does not accept a negative amount")
		return false
	if _money < amount:
		return false
	if amount > 0:
		_money -= amount
		money_changed.emit(_money, -amount, reason)
	return true

func add_subscribers(amount: int, reason: StringName) -> void:
	if amount < 0:
		push_error("Subscribers are lifetime progress and cannot be decreased")
		return
	if amount == 0:
		return
	_subscribers += amount
	subscribers_changed.emit(_subscribers, amount, reason)

func restore_from_save_once(saved_money: int, saved_subscribers: int) -> bool:
	if _profile_restored or saved_money < 0 or saved_subscribers < _subscribers:
		return false
	_money = saved_money
	_subscribers = saved_subscribers
	_profile_restored = true
	profile_restored.emit(_money, _subscribers)
	return true
