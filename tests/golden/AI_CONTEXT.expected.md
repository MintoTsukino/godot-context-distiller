# AI Context

- Project: mini_project
- Level: full

## Project Overview

- Main Scene: `res://scenes/main.tscn`
- Autoloads:
  - `GameState` -> `res://scripts/game_state.gd` (singleton)

## Hotspots

### Largest Scripts

| Script | Lines | Functions | Signals | Exports |
|---|---:|---:|---:|---:|
| `res://scripts/player.gd` | 20 | 3 | 1 | 0 |
| `res://scripts/enemy_base.gd` | 14 | 2 | 2 | 0 |
| `res://scripts/spawner.gd` | 14 | 2 | 0 | 0 |
| `res://scripts/item_data.gd` | 11 | 0 | 0 | 0 |
| `res://scripts/game_state.gd` | 7 | 1 | 0 | 0 |

### Most Functions

| Script | Functions | Lines |
|---|---:|---:|
| `res://scripts/player.gd` | 3 | 20 |
| `res://scripts/enemy_base.gd` | 2 | 14 |
| `res://scripts/spawner.gd` | 2 | 14 |
| `res://scripts/game_state.gd` | 1 | 7 |

### Largest Scenes

| Scene | Nodes | Attached Scripts | Signal Connections |
|---|---:|---:|---:|
| `res://scenes/main.tscn` | 3 | 1 | 1 |
| `res://scenes/enemy_slot.tscn` | 2 | 1 | 0 |

### Most Connected Scenes

| Scene | Signal Connections | Nodes |
|---|---:|---:|
| `res://scenes/main.tscn` | 1 | 3 |

## Scenes

### `res://scenes/main.tscn`
- Root Type: `Node2D`
- Nodes: 3
- Attached Scripts:
  - `Player` -> `res://scripts/player.gd`
- Instanced Scenes/Resources:
  - `EnemySlot` -> `res://scenes/enemy_slot.tscn`
- Node Tree:
  - `Main` (Node2D)
  - `Player` (CharacterBody2D) parent=`.`
  - `EnemySlot` (unknown) parent=`.`
- Signal Connections:
  - `health_changed`: `Player` -> `Player._on_health_changed()`

### `res://scenes/enemy_slot.tscn`
- Root Type: `CharacterBody2D`
- Nodes: 2
- Attached Scripts:
  - `EnemySlot` -> `res://scripts/enemy_base.gd`
- Node Tree:
  - `EnemySlot` (CharacterBody2D)
  - `Label` (Label) parent=`.`

## Scripts

Scripts are ordered by autoloads, main scene, size hotspots, function hotspots, important scenes, then path.

### `res://scripts/game_state.gd` - class `GameState` - extends `Node`
- Functions:
  - `advance_level()`

### `res://scripts/player.gd` - class `Player` - extends `CharacterBody2D`
- Signals:
  - `health_changed(new_hp)`
- Functions:
  - `take_damage(amount: int)`
  - `_on_health_changed(new_hp: int)`
  - `_notify_generic(event_name: String)`
- Dependencies:
  - `res://scripts/enemy_base.gd`

### `res://scripts/enemy_base.gd` - class `EnemyBase` - extends `CharacterBody2D`
- Signals:
  - `defeated`
  - `damaged(amount)`
- Functions:
  - `die()`
  - `take_damage(amount: int)`

### `res://scripts/spawner.gd` - class `Spawner` - extends `Node`
- Functions:
  - `spawn_wave()`
  - `_ready()`
- Dependencies:
  - `res://scripts/enemy_base.gd`

### `res://scripts/item_data.gd` - class `ItemData` - extends `Resource`
- No public structure found.

## Data

No `.json`, `.tres`, or `.res` files found.

## Signals

- `defeated`
- `damaged(amount)`
- `health_changed(new_hp)`
- `health_changed`

## Signal Catalog

### `res://scripts/enemy_base.gd`
- Declares: `defeated`, `damaged(amount)`
- Emits: `defeated`, `damaged`

### `res://scripts/player.gd`
- Declares: `health_changed(new_hp)`
- Emits: `health_changed`

### `res://scripts/spawner.gd`
- Connects: `wave_started`

## Dependency Graph

```mermaid
graph TD
  res___scenes_enemy_slot_tscn["res://scenes/enemy_slot.tscn"] --> res___scripts_enemy_base_gd["res://scripts/enemy_base.gd"]
  res___scenes_main_tscn["res://scenes/main.tscn"] --> res___scripts_player_gd["res://scripts/player.gd"]
  res___scenes_main_tscn["res://scenes/main.tscn"] --> res___scenes_enemy_slot_tscn["res://scenes/enemy_slot.tscn"]
  res___scripts_player_gd["res://scripts/player.gd"] --> res___scripts_enemy_base_gd["res://scripts/enemy_base.gd"]
  res___scripts_spawner_gd["res://scripts/spawner.gd"] --> res___scripts_enemy_base_gd["res://scripts/enemy_base.gd"]
```