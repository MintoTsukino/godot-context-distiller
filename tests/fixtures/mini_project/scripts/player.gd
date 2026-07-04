extends CharacterBody2D
class_name Player

signal health_changed(new_hp)

const EnemyBase = preload("res://scripts/enemy_base.gd")

var hp: int = 100
var speed: float = 300.0

func take_damage(amount: int) -> void:
	hp -= amount
	emit_signal("health_changed", hp)

func _on_health_changed(new_hp: int) -> void:
	if new_hp <= 0:
		queue_free()

func _notify_generic(event_name: String) -> void:
	emit_signal(event_name)
