extends CharacterBody2D
class_name EnemyBase

signal defeated
signal damaged(amount)

var max_hp: int = 50
var attack_damage: int = 10

func die() -> void:
	emit_signal("defeated")

func take_damage(amount: int) -> void:
	damaged.emit(amount)
