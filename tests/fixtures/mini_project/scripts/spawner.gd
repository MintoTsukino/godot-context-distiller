extends Node
class_name Spawner

const EnemyBase = preload("res://scripts/enemy_base.gd")

var spawn_count: int = 3

func spawn_wave() -> void:
	for i in range(spawn_count):
		var enemy = EnemyBase.new()
		add_child(enemy)

func _ready() -> void:
	EventBus.connect("wave_started", self, "_on_wave_started")
