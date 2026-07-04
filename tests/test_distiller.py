import json
import sys
import unittest
from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL_ROOT))

import godot_context_distiller as gcd

FIXTURE_ROOT = Path(__file__).resolve().parent / "fixtures" / "mini_project"
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


def _normalize_markdown(markdown: str) -> str:
    # Strip machine-specific lines so golden comparisons are portable across
    # checkouts: "- Generated:" (timestamp) and "- Root:" (absolute path).
    skip_prefixes = ("- Generated:", "- Root:")
    lines = [line for line in markdown.splitlines() if not line.startswith(skip_prefixes)]
    return "\n".join(lines)


class TestCleanCodeLine(unittest.TestCase):
    def test_strips_comment(self):
        self.assertEqual(gcd.clean_code_line("var hp = 100 # max health"), "var hp = 100")

    def test_keeps_line_without_hash(self):
        self.assertEqual(gcd.clean_code_line("var hp = 100"), "var hp = 100")


class TestParseAttrs(unittest.TestCase):
    def test_basic(self):
        attrs = gcd.parse_attrs('name="Player" type="CharacterBody2D"')
        self.assertEqual(attrs, {"name": "Player", "type": "CharacterBody2D"})


class TestParseScript(unittest.TestCase):
    def test_extracts_signal_and_functions(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "player.gd")
        self.assertEqual(info.class_name, "Player")
        self.assertEqual(info.extends, "CharacterBody2D")
        self.assertIn("health_changed(new_hp)", info.signals)
        self.assertTrue(any(f.startswith("take_damage") for f in info.functions))
        self.assertIn("res://scripts/enemy_base.gd", info.dependencies)

    def test_dependency_referenced_by_two_scripts(self):
        player = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "player.gd")
        spawner = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "spawner.gd")
        self.assertIn("res://scripts/enemy_base.gd", player.dependencies)
        self.assertIn("res://scripts/enemy_base.gd", spawner.dependencies)


class TestScanProject(unittest.TestCase):
    def test_finds_autoload_and_main_scene(self):
        context = gcd.scan_project(FIXTURE_ROOT)
        self.assertTrue(context.autoloads)
        self.assertEqual(context.autoloads[0].name, "GameState")
        self.assertEqual(context.main_scene, "res://scenes/main.tscn")


class TestStringAndCommentHandling(unittest.TestCase):
    """Phase 1で修正した2つのパース精度バグの回帰テスト(修正後の正しい挙動を固定)。"""

    def test_multiline_string_does_not_leak_into_functions(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "item_data.gd")
        # """...""" の内部はコードとして評価しない。func風の行がFunctionsに漏れてはいけない
        self.assertNotIn("trapped_function()", info.functions)

    def test_inline_hash_inside_string_is_preserved(self):
        categories = gcd.build_balance_categories(FIXTURE_ROOT)
        entries = gcd.extract_balance_entries_from_text(
            FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "item_data.gd", "script", categories
        )
        names = [entry.name for entry in entries]
        # 文字列内の "#" はコメント開始として扱わない。SHOP_LABELの999が検出されるべき
        self.assertIn("SHOP_LABEL", names)


class TestProjectBalanceOverrides(unittest.TestCase):
    def setUp(self):
        self.config_path = FIXTURE_ROOT / ".distiller.json"
        self.assertFalse(self.config_path.exists(), "fixture should not ship a config file")

    def tearDown(self):
        if self.config_path.exists():
            self.config_path.unlink()

    def test_no_config_matches_default_categories(self):
        categories = gcd.build_balance_categories(FIXTURE_ROOT)
        self.assertEqual(categories, gcd.load_default_balance_categories())

    def test_add_keywords_extends_existing_category(self):
        self.config_path.write_text(
            json.dumps({"add_keywords": {"Core Stats": ["poise"]}}), encoding="utf-8"
        )
        categories = dict(gcd.build_balance_categories(FIXTURE_ROOT))
        self.assertIn("poise", categories["Core Stats"])

    def test_exclude_keywords_removes_from_category(self):
        self.config_path.write_text(json.dumps({"exclude_keywords": ["fish"]}), encoding="utf-8")
        categories = dict(gcd.build_balance_categories(FIXTURE_ROOT))
        self.assertNotIn("fish", categories["Economy / Rewards"])
        self.assertIn("gold", categories["Economy / Rewards"])

    def test_add_categories_creates_new_category(self):
        self.config_path.write_text(
            json.dumps({"add_categories": [{"name": "Posture", "keywords": ["stance_gauge"]}]}),
            encoding="utf-8",
        )
        names = [name for name, _ in gcd.build_balance_categories(FIXTURE_ROOT)]
        self.assertIn("Posture", names)

    def test_malformed_config_falls_back_to_default_with_warning(self):
        self.config_path.write_text("{not valid json", encoding="utf-8")
        logs = []
        categories = gcd.build_balance_categories(FIXTURE_ROOT, log=logs.append)
        self.assertEqual(categories, gcd.load_default_balance_categories())
        self.assertTrue(any(".distiller.json" in message for message in logs))


class TestHotspotOrdering(unittest.TestCase):
    def setUp(self):
        self.config_path = FIXTURE_ROOT / ".distiller.json"
        self.assertFalse(self.config_path.exists(), "fixture should not ship a config file")

    def tearDown(self):
        if self.config_path.exists():
            self.config_path.unlink()

    def test_most_referenced_script_ranks_above_unreferenced_peers(self):
        context = gcd.scan_project(FIXTURE_ROOT)
        ordered = gcd.ordered_scripts_for_context(context, hotspot_limit=10)
        paths = [script.path for script in ordered]
        # enemy_base.gd is preloaded by both player.gd and spawner.gd (ref count 2);
        # item_data.gd and game_state.gd are not preloaded by anything (ref count 0).
        self.assertLess(paths.index("res://scripts/enemy_base.gd"), paths.index("res://scripts/item_data.gd"))

    def test_pinned_script_ranks_right_after_autoloads(self):
        self.config_path.write_text(
            json.dumps({"pinned_scripts": ["res://scripts/item_data.gd"]}), encoding="utf-8"
        )
        context = gcd.scan_project(FIXTURE_ROOT)
        pinned = gcd.get_pinned_scripts(FIXTURE_ROOT)
        ordered = gcd.ordered_scripts_for_context(context, hotspot_limit=10, pinned_scripts=pinned)
        paths = [script.path for script in ordered]
        autoload_count = len(context.autoloads)
        self.assertEqual(paths[autoload_count], "res://scripts/item_data.gd")


class TestSignalCatalog(unittest.TestCase):
    def test_string_literal_emit_is_captured(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "player.gd")
        self.assertIn("health_changed", info.emits)

    def test_variable_based_emit_is_not_captured(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "player.gd")
        # emit_signal(event_name) は変数経由なので拾ってはいけない
        self.assertNotIn("event_name", info.emits)
        self.assertEqual(len(info.emits), 1)

    def test_string_literal_connect_is_captured(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "spawner.gd")
        self.assertIn("wave_started", info.connects)

    def test_declared_signal_still_tracked(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "enemy_base.gd")
        self.assertIn("defeated", info.signals)
        self.assertIn("defeated", info.emits)

    def test_native_emit_syntax_is_captured(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "enemy_base.gd")
        # Godot 4 native syntax: `damaged.emit(amount)` (no emit_signal() call)
        self.assertIn("damaged", info.emits)

    def test_native_emit_ignores_undeclared_identifiers(self):
        info = gcd.parse_script(FIXTURE_ROOT, FIXTURE_ROOT / "scripts" / "spawner.gd")
        # spawner.gd declares no signals; nothing should ever land in emits via .emit()
        self.assertEqual(info.emits, [])


class TestGoldenOutput(unittest.TestCase):
    def test_generate_markdown_golden(self):
        context = gcd.scan_project(FIXTURE_ROOT)
        markdown = _normalize_markdown(gcd.generate_markdown(context, level="full"))
        golden_path = GOLDEN_DIR / "AI_CONTEXT.expected.md"
        if not golden_path.exists():
            golden_path.write_text(markdown, encoding="utf-8")
            self.skipTest("golden file created, re-run to compare")
        expected = _normalize_markdown(golden_path.read_text(encoding="utf-8"))
        self.assertEqual(markdown, expected)

    def test_generate_balance_markdown_golden(self):
        context = gcd.scan_project(FIXTURE_ROOT)
        categories = gcd.build_balance_categories(FIXTURE_ROOT)
        entries = gcd.collect_balance_entries(FIXTURE_ROOT, categories)
        markdown = _normalize_markdown(
            gcd.generate_balance_markdown(context, entries, categories, level="full")
        )
        golden_path = GOLDEN_DIR / "BALANCE_CONTEXT.expected.md"
        if not golden_path.exists():
            golden_path.write_text(markdown, encoding="utf-8")
            self.skipTest("golden file created, re-run to compare")
        expected = _normalize_markdown(golden_path.read_text(encoding="utf-8"))
        self.assertEqual(markdown, expected)

    def test_golden_files_do_not_leak_local_absolute_paths(self):
        for name in ("AI_CONTEXT.expected.md", "BALANCE_CONTEXT.expected.md"):
            content = (GOLDEN_DIR / name).read_text(encoding="utf-8")
            self.assertNotIn(str(TOOL_ROOT), content, f"{name} embeds a local absolute path")


if __name__ == "__main__":
    unittest.main()
