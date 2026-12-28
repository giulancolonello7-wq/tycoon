class_name PCSessionConfig
extends Resource

@export var mode_id: StringName = &"LIVE"
@export_range(0.1, 600.0, 0.1) var progress_seconds: float = 30.0
@export_range(0.0, 600.0, 0.1) var editing_seconds: float = 10.0
@export_range(0, 1000000000, 1) var minimum_views: int = 40
@export_range(0, 1000000000, 1) var maximum_views: int = 120
@export_range(0.0, 1000000.0, 0.1) var money_per_1000_views: float = 35.0
@export_range(0.0, 1000000.0, 0.1) var subscribers_per_1000_views: float = 2.0
@export_range(0, 1000000, 1) var minimum_subscribers_per_session: int = 1
@export_range(0.0, 10.0, 0.05) var quality_multiplier_cap: float = 2.0

func is_valid() -> bool:
	return (
		(mode_id == &"LIVE" or mode_id == &"VIDEO")
		and progress_seconds > 0.0
		and editing_seconds >= 0.0
		and minimum_views >= 0
		and maximum_views >= minimum_views
		and money_per_1000_views >= 0.0
		and subscribers_per_1000_views >= 0.0
		and minimum_subscribers_per_session >= 0
		and quality_multiplier_cap >= 1.0
	)
