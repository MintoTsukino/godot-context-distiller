extends Node
class_name GameState

var current_level: int = 1

func advance_level() -> void:
	current_level += 1
