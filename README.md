# Godot Context Distiller

GodotプロジェクトをAIに渡しやすい `AI_CONTEXT.md` にまとめる自分用ツール。

## 使い方

1. `GodotContextDistiller.bat` をダブルクリック
2. Godotプロジェクトフォルダを選ぶ
3. 出力レベルを選ぶ
4. 出力タイプを選ぶ
5. `Context を生成` を押す

## 出力タイプ

- Project Context: `AI_CONTEXT.md` を生成
- Balance Context: 数値バランス用の `BALANCE_CONTEXT.md` を生成
- Both: 両方を生成

## 出力レベル

- Short: AIにすぐ貼る短めメモ
- Medium: 普段使いの標準メモ
- Full: できるだけ全部見る詳しめメモ

## 見るもの

- `project.godot`: プロジェクト名、main scene、autoload
- `*.tscn`: ノード、アタッチスクリプト、シグナル接続
- `*.gd`: `class_name`、`extends`、`signal`、`@export`、`func`、`preload/load`
- `*.json`: トップレベルキー
- `*.tres` / `*.res`: resource type、参照リソース

## Hotspots

`AI_CONTEXT.md` には巨大化している場所のランキングも出る。

- Largest Scripts: 行数が多いスクリプト
- Most Functions: 関数が多いスクリプト
- Largest Scenes: ノード数が多いシーン
- Most Connected Scenes: シグナル接続が多いシーン

`Scenes` 章は main scene を先頭にして、その後はノード数・アタッチスクリプト数が多い順に並ぶ。
`Scripts` 章は autoload、main scene、巨大スクリプト、関数が多いスクリプト、重要シーンに付いているスクリプトを先に出す。

## Balance Context

`BALANCE_CONTEXT.md` は、ゲームバランスに関係しそうな数値だけを抜き出す。

- HP、攻撃力、防御力、速度、経験値
- クールダウン、効果時間、DPS、状態異常
- 価格、コスト、報酬、ドロップ率、レアリティ
- スポーン数、階層、ボス、敵配置
- 装備 `.tres` や JSON 内の数値

## 除外するもの

- `.godot/`
- `.claude/`
- `.codex/`
- `.import/`
- `.git/`
- `*.import`

## License

MIT. See `LICENSE`.
