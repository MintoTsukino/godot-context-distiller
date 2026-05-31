# Godot Context Distiller

Godot Context Distiller is a small GUI tool that turns a Godot project into AI-readable context files.

It is not a file compressor. It is a semantic compression tool for AI-assisted game development.

## What It Generates

### `AI_CONTEXT.md`

A project overview for LLMs and coding agents.

It extracts:

- Project name, main scene, and autoloads from `project.godot`
- Scene structure from `*.tscn`
- Attached scripts and instanced scenes/resources
- `class_name`, `extends`, `signal`, `@export`, `func`, and `preload/load` from `*.gd`
- Top-level JSON keys
- Resource type and references from `*.tres` / `*.res`
- Hotspots such as largest scripts, most functions, and largest scenes

### `BALANCE_CONTEXT.md`

A numeric balance overview for tuning gameplay.

It extracts balance-looking numbers such as:

- HP, attack, defense, speed, XP
- Cooldowns, durations, DPS, status effects
- Prices, costs, rewards, drop values, rarity
- Spawn counts, floors, bosses, enemy placement
- Equipment values from `.tres` resources
- Numeric values from JSON data

## Why

Modern AI tools cannot always read an entire game project at once.

But they usually do not need every line of code. They need the project structure, responsibilities, dependencies, scene layout, key scripts, and important gameplay numbers.

Godot Context Distiller creates that handoff document automatically.

## Usage

On Windows:

1. Double-click `GodotContextDistiller.bat`
2. Select a Godot project folder
3. Choose an output level
4. Choose an output type
5. Press the generate button

No command-line workflow is required for normal use.

## Output Types

- `Project Context`: generates `AI_CONTEXT.md`
- `Balance Context`: generates `BALANCE_CONTEXT.md`
- `Both`: generates both files

## Output Levels

- `Short`: small context for quick AI prompts
- `Medium`: default project overview
- `Full`: more complete extraction

## CLI Usage

The GUI is the main workflow, but the tool can also run from the command line:

```powershell
python godot_context_distiller.py "D:\path\to\godot_project"
python godot_context_distiller.py "D:\path\to\godot_project" --mode balance
python godot_context_distiller.py "D:\path\to\godot_project" --mode both --level full
```

## Excluded by Default

The scanner ignores:

- `.godot/`
- `.claude/`
- `.codex/`
- `.import/`
- `.git/`
- `*.import`

Generated context files are also ignored by this repository's `.gitignore`:

- `AI_CONTEXT.md`
- `BALANCE_CONTEXT.md`

This helps avoid accidentally publishing private project structure or game balance data.

## Requirements

- Python 3
- Tkinter, included with most standard Python installations
- Windows is the primary tested target

## Status

Early personal-tool release. It is useful, but intentionally simple.

The parser is heuristic, not a full Godot parser. It favors practical AI handoff context over perfect source-code understanding.

## License

MIT. See `LICENSE`.

---

# 日本語

Godot Context Distiller は、GodotプロジェクトをAIに渡しやすいコンテキストファイルへ変換する小さなGUIツールです。

ファイル圧縮ツールではなく、AI開発のための「意味圧縮」ツールです。

## 生成するもの

### `AI_CONTEXT.md`

LLMやコーディングエージェントに渡すためのプロジェクト概要です。

抽出するもの:

- `project.godot` からプロジェクト名、main scene、autoload
- `*.tscn` からシーン構造
- アタッチされたスクリプト、インスタンス化されたシーン/リソース
- `*.gd` から `class_name`、`extends`、`signal`、`@export`、`func`、`preload/load`
- JSONのトップレベルキー
- `.tres` / `.res` の resource type と参照
- 巨大スクリプト、関数が多いスクリプト、巨大シーンなどのHotspots

### `BALANCE_CONTEXT.md`

ゲームバランス調整用の数値概要です。

抽出する数値の例:

- HP、攻撃力、防御力、速度、経験値
- クールダウン、効果時間、DPS、状態異常
- 価格、コスト、報酬、ドロップ、レアリティ
- スポーン数、階層、ボス、敵配置
- `.tres` の装備数値
- JSON内の数値

## 使い方

Windowsでは:

1. `GodotContextDistiller.bat` をダブルクリック
2. Godotプロジェクトフォルダを選ぶ
3. 出力レベルを選ぶ
4. 出力タイプを選ぶ
5. `Context を生成` を押す

普段使いではCLIを意識しなくてOKです。

## 出力タイプ

- `Project Context`: `AI_CONTEXT.md` を生成
- `Balance Context`: `BALANCE_CONTEXT.md` を生成
- `Both`: 両方を生成

## 注意

生成される `AI_CONTEXT.md` と `BALANCE_CONTEXT.md` には、プロジェクト構造やゲームバランス情報が含まれます。

公開リポジトリへ誤って載せないよう、このリポジトリの `.gitignore` では除外しています。
