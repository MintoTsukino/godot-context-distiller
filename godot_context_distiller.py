from __future__ import annotations

import argparse
import json
import os
import queue
import re
import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, ttk


APP_TITLE = "Godot Context Distiller"

EXCLUDE_DIRS = {
    ".claude",
    ".codex",
    ".git",
    ".godot",
    ".import",
    ".vscode",
    "__pycache__",
}

EXCLUDE_FILE_SUFFIXES = {
    ".import",
}

SCRIPT_SUFFIX = ".gd"
SCENE_SUFFIX = ".tscn"
RESOURCE_SUFFIXES = {".tres", ".res"}
DATA_SUFFIX = ".json"

ATTR_RE = re.compile(r"(\w+)=((?:\"[^\"]*\")|(?:'[^']*')|(?:[^\s]+))")
NUMERIC_RE = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
ASSIGNMENT_RE = re.compile(
    r"^(?:@export\s+)?(?:(?:var|const)\s+)?([A-Za-z_][A-Za-z0-9_\.]*)"
    r"(?:\s*:\s*[^=]+)?\s*(?::=|=)\s*(.+)$"
)
DICT_ENTRY_RE = re.compile(r"^[\"']?([A-Za-z_][A-Za-z0-9_]*)[\"']?\s*:\s*(.+)$")

DEFAULT_CATEGORIES_FILENAME = "balance_categories.default.json"
PROJECT_CONFIG_FILENAME = ".distiller.json"

BalanceCategories = List[Tuple[str, Tuple[str, ...]]]


def _tool_dir() -> Path:
    return Path(__file__).resolve().parent


def load_default_balance_categories() -> BalanceCategories:
    config_path = _tool_dir() / DEFAULT_CATEGORIES_FILENAME
    data = json.loads(config_path.read_text(encoding="utf-8"))
    return [(category["name"], tuple(category["keywords"])) for category in data["categories"]]


def load_project_config(
    root: Path, log: Optional[Callable[[str], None]] = None
) -> Dict[str, object]:
    config_path = root / PROJECT_CONFIG_FILENAME
    if not config_path.exists():
        return {}
    try:
        return json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        if log:
            log(f"{PROJECT_CONFIG_FILENAME} の読み込みに失敗、デフォルト設定のみで続行: {exc}")
        return {}


def get_pinned_scripts(root: Path, log: Optional[Callable[[str], None]] = None) -> List[str]:
    overrides = load_project_config(root, log=log)
    return list(overrides.get("pinned_scripts", []))


def build_reference_counts(context: ProjectContext) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for script in context.scripts:
        for dependency in script.dependencies:
            counts[dependency] = counts.get(dependency, 0) + 1
    return counts


def build_balance_categories(
    root: Path, log: Optional[Callable[[str], None]] = None
) -> BalanceCategories:
    categories: List[Tuple[str, List[str]]] = [
        (name, list(keywords)) for name, keywords in load_default_balance_categories()
    ]
    overrides = load_project_config(root, log=log)

    for extra in overrides.get("add_categories", []):
        categories.append((extra["name"], list(extra.get("keywords", []))))

    for category_name, extra_keywords in overrides.get("add_keywords", {}).items():
        for name, keywords in categories:
            if name == category_name:
                keywords.extend(extra_keywords)
                break

    exclude = set(overrides.get("exclude_keywords", []))
    if exclude:
        categories = [(name, [kw for kw in keywords if kw not in exclude]) for name, keywords in categories]

    return [(name, tuple(keywords)) for name, keywords in categories]

BALANCE_UI_NOISE_HINTS = (
    "color(",
    "font",
    "draw_",
    "_draw",
    "rect2",
    "vector2",
    "panel",
    "button",
    "origin",
    "screen",
    "mouse",
    "alpha",
)


@dataclass
class Autoload:
    name: str
    path: str
    singleton: bool = True


@dataclass
class ScriptInfo:
    path: str
    line_count: int = 0
    class_name: Optional[str] = None
    extends: Optional[str] = None
    signals: List[str] = field(default_factory=list)
    emits: List[str] = field(default_factory=list)
    connects: List[str] = field(default_factory=list)
    exports: List[str] = field(default_factory=list)
    functions: List[str] = field(default_factory=list)
    dependencies: List[str] = field(default_factory=list)


@dataclass
class SceneNode:
    name: str
    type_name: Optional[str] = None
    parent: Optional[str] = None
    script: Optional[str] = None
    instance: Optional[str] = None


@dataclass
class SceneConnection:
    signal: str
    from_node: str
    to_node: str
    method: str


@dataclass
class SceneInfo:
    path: str
    root_type: Optional[str] = None
    ext_resources: Dict[str, str] = field(default_factory=dict)
    nodes: List[SceneNode] = field(default_factory=list)
    connections: List[SceneConnection] = field(default_factory=list)


@dataclass
class ResourceInfo:
    path: str
    resource_type: Optional[str] = None
    script_class: Optional[str] = None
    ext_resources: List[str] = field(default_factory=list)


@dataclass
class JsonInfo:
    path: str
    summary: str
    keys: List[str] = field(default_factory=list)


@dataclass
class BalanceEntry:
    path: str
    line: int
    name: str
    value: str
    category: str
    source_type: str
    raw: str


@dataclass
class ProjectContext:
    root: Path
    project_name: Optional[str] = None
    main_scene: Optional[str] = None
    autoloads: List[Autoload] = field(default_factory=list)
    scenes: List[SceneInfo] = field(default_factory=list)
    scripts: List[ScriptInfo] = field(default_factory=list)
    resources: List[ResourceInfo] = field(default_factory=list)
    json_files: List[JsonInfo] = field(default_factory=list)


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp932"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def path_to_res(root: Path, path: Path) -> str:
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return str(path)
    return "res://" + rel.as_posix()


def res_to_path(root: Path, value: str) -> Path:
    value = value.strip()
    if value.startswith("res://"):
        return root / value[len("res://") :]
    return root / value


def strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def parse_attrs(text: str) -> Dict[str, str]:
    attrs: Dict[str, str] = {}
    for match in ATTR_RE.finditer(text):
        attrs[match.group(1)] = strip_quotes(match.group(2))
    return attrs


def clean_code_line(line: str) -> str:
    quote_char: Optional[str] = None
    for index, char in enumerate(line):
        if quote_char:
            if char == quote_char:
                quote_char = None
            continue
        if char in ("'", '"'):
            quote_char = char
            continue
        if char == "#":
            return line[:index].rstrip()
    return line.rstrip()


def iter_code_lines(text: str) -> Iterable[Tuple[int, str]]:
    """(line_no, line)を返す。三重引用符文字列("\"\"\"..."\"\"\"'''...''')の内部は
    コードとして評価しないよう、開始行以降を空行としてスキップする。"""
    in_triple: Optional[str] = None
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line
        if in_triple:
            close_at = line.find(in_triple)
            if close_at == -1:
                continue
            line = line[close_at + 3:]
            in_triple = None

        for triple in ('"""', "'''"):
            start_at = line.find(triple)
            if start_at == -1:
                continue
            remainder = line[start_at + 3:]
            close_at = remainder.find(triple)
            if close_at != -1:
                continue
            line = line[:start_at]
            in_triple = triple
            break

        yield line_no, line


def unique_preserve(values: Iterable[str]) -> List[str]:
    seen = set()
    result: List[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def iter_project_files(root: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in EXCLUDE_DIRS]
        for filename in filenames:
            path = Path(dirpath) / filename
            if any(filename.endswith(suffix) for suffix in EXCLUDE_FILE_SUFFIXES):
                continue
            if path.name == "project.godot":
                yield path
                continue
            if path.suffix in {SCRIPT_SUFFIX, SCENE_SUFFIX, DATA_SUFFIX} | RESOURCE_SUFFIXES:
                yield path


def parse_project_godot(root: Path) -> Tuple[Optional[str], Optional[str], List[Autoload]]:
    project_file = root / "project.godot"
    if not project_file.exists():
        return None, None, []

    project_name: Optional[str] = None
    main_scene: Optional[str] = None
    autoloads: List[Autoload] = []
    section: Optional[str] = None

    for raw_line in read_text(project_file).splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue

        if "=" not in line:
            continue

        key, raw_value = line.split("=", 1)
        key = key.strip()
        value = strip_quotes(raw_value.strip())

        if key == "application/config/name":
            project_name = value
        elif key == "run/main_scene":
            main_scene = value
        elif section == "autoload":
            singleton = value.startswith("*")
            path = value.lstrip("*")
            autoloads.append(Autoload(name=key, path=path, singleton=singleton))

    return project_name, main_scene, autoloads


def parse_script(root: Path, path: Path) -> ScriptInfo:
    info = ScriptInfo(path=path_to_res(root, path))
    dependencies: List[str] = []
    emits: List[str] = []
    connects: List[str] = []
    text = read_text(path)
    info.line_count = len(text.splitlines())

    for _line_no, raw_line in iter_code_lines(text):
        line = clean_code_line(raw_line).strip()
        if not line:
            continue

        class_match = re.match(r"^class_name\s+([A-Za-z_][A-Za-z0-9_]*)", line)
        if class_match:
            info.class_name = class_match.group(1)
            continue

        extends_match = re.match(r"^extends\s+(.+)$", line)
        if extends_match:
            info.extends = extends_match.group(1).strip()
            continue

        signal_match = re.match(r"^signal\s+([A-Za-z_][A-Za-z0-9_]*(?:\s*\([^)]*\))?)", line)
        if signal_match:
            info.signals.append(signal_match.group(1).strip())
            continue

        if line.startswith("@export") or line.startswith("export"):
            info.exports.append(line)

        func_match = re.match(
            r"^(?:static\s+)?func\s+([A-Za-z_][A-Za-z0-9_]*\s*\([^)]*\))", line
        )
        if func_match:
            info.functions.append(func_match.group(1).strip())

        for dep_match in re.finditer(r"\b(?:preload|load)\(\s*[\"'](res://[^\"']+)[\"']\s*\)", line):
            dependencies.append(dep_match.group(1))

        for emit_match in re.finditer(r"\bemit_signal\(\s*[\"'](\w+)[\"']", line):
            emits.append(emit_match.group(1))

        for connect_match in re.finditer(r"\bconnect\(\s*[\"'](\w+)[\"']", line):
            connects.append(connect_match.group(1))

    info.signals = unique_preserve(info.signals)
    info.exports = unique_preserve(info.exports)
    info.functions = unique_preserve(info.functions)
    info.dependencies = unique_preserve(dependencies)

    # Godot 4 native `signal_name.emit(...)` syntax. Cross-checked against this
    # script's own declared signal names (not a string literal) so we only
    # report identifiers that are statically known to be signals here, not any
    # ".emit()" call on an arbitrary object.
    declared_signal_names = {re.match(r"^\w+", sig).group(0) for sig in info.signals}
    if declared_signal_names:
        for _line_no, raw_line in iter_code_lines(text):
            line = clean_code_line(raw_line).strip()
            for native_emit_match in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\.emit\(", line):
                name = native_emit_match.group(1)
                if name in declared_signal_names:
                    emits.append(name)

    info.emits = unique_preserve(emits)
    info.connects = unique_preserve(connects)
    return info


def parse_scene(root: Path, path: Path) -> SceneInfo:
    info = SceneInfo(path=path_to_res(root, path))
    current_node: Optional[SceneNode] = None

    for raw_line in read_text(path).splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("[ext_resource"):
            attrs = parse_attrs(line)
            resource_id = attrs.get("id")
            resource_path = attrs.get("path")
            if resource_id and resource_path:
                info.ext_resources[resource_id] = resource_path
            continue

        if line.startswith("[node"):
            attrs = parse_attrs(line)
            node = SceneNode(
                name=attrs.get("name", "(unnamed)"),
                type_name=attrs.get("type"),
                parent=attrs.get("parent"),
            )
            instance_value = attrs.get("instance")
            if instance_value:
                instance_id = extract_ext_resource_id(instance_value)
                node.instance = info.ext_resources.get(instance_id, instance_value)
            if not info.nodes:
                info.root_type = node.type_name
            info.nodes.append(node)
            current_node = node
            continue

        if line.startswith("[connection"):
            attrs = parse_attrs(line)
            info.connections.append(
                SceneConnection(
                    signal=attrs.get("signal", ""),
                    from_node=attrs.get("from", ""),
                    to_node=attrs.get("to", ""),
                    method=attrs.get("method", ""),
                )
            )
            current_node = None
            continue

        if current_node and line.startswith("script"):
            resource_id = extract_ext_resource_id(line)
            if resource_id:
                current_node.script = info.ext_resources.get(resource_id, resource_id)

    return info


def extract_ext_resource_id(value: str) -> Optional[str]:
    match = re.search(r"ExtResource\(\s*[\"']?([^\"')]+)[\"']?\s*\)", value)
    if match:
        return match.group(1)
    return None


def parse_resource(root: Path, path: Path) -> ResourceInfo:
    info = ResourceInfo(path=path_to_res(root, path))
    ext_resources: List[str] = []

    for raw_line in read_text(path).splitlines():
        line = raw_line.strip()
        if line.startswith("[gd_resource"):
            attrs = parse_attrs(line)
            info.resource_type = attrs.get("type")
            info.script_class = attrs.get("script_class")
        elif line.startswith("[ext_resource"):
            attrs = parse_attrs(line)
            resource_path = attrs.get("path")
            if resource_path:
                ext_resources.append(resource_path)

    info.ext_resources = unique_preserve(ext_resources)
    return info


def parse_json_file(root: Path, path: Path) -> JsonInfo:
    text = read_text(path)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return JsonInfo(
            path=path_to_res(root, path),
            summary=f"invalid json ({exc.msg} at line {exc.lineno})",
        )

    if isinstance(data, dict):
        keys = list(data.keys())
        return JsonInfo(
            path=path_to_res(root, path),
            summary=f"object with {len(keys)} top-level keys",
            keys=[str(key) for key in keys],
        )

    if isinstance(data, list):
        keys: List[str] = []
        for item in data:
            if isinstance(item, dict):
                keys = [str(key) for key in item.keys()]
                break
        return JsonInfo(
            path=path_to_res(root, path),
            summary=f"array with {len(data)} items",
            keys=keys,
        )

    return JsonInfo(path=path_to_res(root, path), summary=type(data).__name__)


def category_for_text(text: str, categories: BalanceCategories) -> Optional[str]:
    haystack = text.lower()
    for category, keywords in categories:
        if any(keyword in haystack for keyword in keywords):
            return category
    return None


def balance_category_for(name: str, raw: str, categories: BalanceCategories) -> Optional[str]:
    return category_for_text(name, categories) or category_for_text(raw, categories)


def should_skip_balance_line(category: str, raw: str) -> bool:
    lower = raw.lower()
    if "extresource(" in lower or "subresource(" in lower or "uid://" in lower:
        return True
    if "color(" in lower:
        return True
    if not any(hint in lower for hint in BALANCE_UI_NOISE_HINTS):
        return False

    strong_keywords = (
        "hp",
        "health",
        "damage",
        "dmg",
        "attack",
        "defense",
        "xp",
        "cooldown",
        "duration",
        "cost",
        "price",
        "reward",
        "drop",
        "spawn",
    )
    if any(keyword in lower for keyword in strong_keywords):
        return False
    return True


def short_value(value: str, max_len: int = 120) -> str:
    value = value.strip().rstrip(",")
    if len(value) <= max_len:
        return value
    return value[: max_len - 3].rstrip() + "..."


def md_cell(value: object) -> str:
    text = str(value).replace("\n", " ").replace("|", "\\|")
    return text


def maybe_balance_entry(
    root: Path,
    path: Path,
    source_type: str,
    line_no: int,
    name: str,
    value: str,
    raw: str,
    categories: BalanceCategories,
) -> Optional[BalanceEntry]:
    if not NUMERIC_RE.search(value):
        return None

    category = category_for_text(name, categories)
    if not category:
        raw_start = raw.lstrip()
        allow_raw_category = (
            source_type != "script"
            or raw_start.startswith("@export")
            or raw_start.startswith("const ")
        )
        if not allow_raw_category:
            return None
        category = category_for_text(raw, categories)
    if not category:
        return None
    if should_skip_balance_line(category, raw):
        return None

    return BalanceEntry(
        path=path_to_res(root, path),
        line=line_no,
        name=name.strip(),
        value=short_value(value),
        category=category,
        source_type=source_type,
        raw=short_value(raw, 160),
    )


def extract_balance_entries_from_text(
    root: Path, path: Path, source_type: str, categories: BalanceCategories
) -> List[BalanceEntry]:
    entries: List[BalanceEntry] = []
    text = read_text(path)
    line_source = iter_code_lines(text) if source_type == "script" else enumerate(
        text.splitlines(), start=1
    )
    for line_no, raw_line in line_source:
        raw = raw_line.strip()
        if not raw or raw.startswith("#") or raw.startswith(";"):
            continue

        if source_type == "script":
            raw = clean_code_line(raw).strip()
        if not raw:
            continue

        assignment = ASSIGNMENT_RE.match(raw)
        if assignment:
            entry = maybe_balance_entry(
                root=root,
                path=path,
                source_type=source_type,
                line_no=line_no,
                name=assignment.group(1),
                value=assignment.group(2),
                raw=raw,
                categories=categories,
            )
            if entry:
                entries.append(entry)
            continue

        dict_entry = DICT_ENTRY_RE.match(raw.rstrip(","))
        if dict_entry:
            entry = maybe_balance_entry(
                root=root,
                path=path,
                source_type=source_type,
                line_no=line_no,
                name=dict_entry.group(1),
                value=dict_entry.group(2),
                raw=raw,
                categories=categories,
            )
            if entry:
                entries.append(entry)

    return entries


def walk_json_balance(
    root: Path,
    path: Path,
    value: object,
    key_path: str,
    entries: List[BalanceEntry],
    categories: BalanceCategories,
) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{key_path}.{key}" if key_path else str(key)
            walk_json_balance(root, path, child, child_path, entries, categories)
    elif isinstance(value, list):
        for idx, child in enumerate(value[:200]):
            child_path = f"{key_path}[{idx}]"
            walk_json_balance(root, path, child, child_path, entries, categories)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        category = balance_category_for(key_path, str(value), categories)
        if category:
            entries.append(
                BalanceEntry(
                    path=path_to_res(root, path),
                    line=0,
                    name=key_path,
                    value=str(value),
                    category=category,
                    source_type="json",
                    raw=f"{key_path}: {value}",
                )
            )


def extract_balance_entries_from_json(
    root: Path, path: Path, categories: BalanceCategories
) -> List[BalanceEntry]:
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError:
        return []
    entries: List[BalanceEntry] = []
    walk_json_balance(root, path, data, "", entries, categories)
    return entries


def collect_balance_entries(
    root: Path, categories: BalanceCategories, log: Optional[Callable[[str], None]] = None
) -> List[BalanceEntry]:
    entries: List[BalanceEntry] = []
    for path in sorted(iter_project_files(root)):
        try:
            if path.suffix == SCRIPT_SUFFIX:
                entries.extend(extract_balance_entries_from_text(root, path, "script", categories))
            elif path.suffix in RESOURCE_SUFFIXES:
                entries.extend(extract_balance_entries_from_text(root, path, "resource", categories))
            elif path.suffix == DATA_SUFFIX:
                entries.extend(extract_balance_entries_from_json(root, path, categories))
        except Exception as exc:
            if log:
                log(f"Balance read failed: {path_to_res(root, path)} ({exc})")

    if log:
        log(f"Balance entries: {len(entries)}")
    return entries


def scan_project(root: Path, log: Optional[Callable[[str], None]] = None) -> ProjectContext:
    root = root.resolve()
    project_name, main_scene, autoloads = parse_project_godot(root)
    context = ProjectContext(
        root=root,
        project_name=project_name,
        main_scene=main_scene,
        autoloads=autoloads,
    )

    files = list(iter_project_files(root))
    if log:
        log(f"対象ファイル: {len(files)}")

    for path in sorted(files):
        if path.name == "project.godot":
            continue
        try:
            if path.suffix == SCRIPT_SUFFIX:
                context.scripts.append(parse_script(root, path))
            elif path.suffix == SCENE_SUFFIX:
                context.scenes.append(parse_scene(root, path))
            elif path.suffix in RESOURCE_SUFFIXES:
                context.resources.append(parse_resource(root, path))
            elif path.suffix == DATA_SUFFIX:
                context.json_files.append(parse_json_file(root, path))
        except Exception as exc:
            if log:
                log(f"読み取り失敗: {path_to_res(root, path)} ({exc})")

    return context


def cap_list(values: List[str], limit: Optional[int]) -> List[str]:
    if limit is None or len(values) <= limit:
        return values
    hidden = len(values) - limit
    return values[:limit] + [f"...and {hidden} more"]


def level_limits(level: str) -> Dict[str, Optional[int]]:
    if level == "short":
        return {"items": 12, "nodes": 8, "functions": 6, "details": 3, "hotspots": 5, "signals": 5}
    if level == "medium":
        return {"items": 40, "nodes": 25, "functions": 20, "details": 12, "hotspots": 10, "signals": 15}
    return {
        "items": None,
        "nodes": None,
        "functions": None,
        "details": None,
        "hotspots": 20,
        "signals": None,
    }


def count_attached_scripts(scene: SceneInfo) -> int:
    return sum(1 for node in scene.nodes if node.script)


def ordered_scenes_for_context(context: ProjectContext) -> List[SceneInfo]:
    main_scene = context.main_scene or ""

    def scene_key(scene: SceneInfo) -> Tuple[int, int, int, int, str]:
        main_rank = 0 if scene.path == main_scene else 1
        return (
            main_rank,
            -len(scene.nodes),
            -count_attached_scripts(scene),
            -len(scene.connections),
            scene.path.lower(),
        )

    return sorted(context.scenes, key=scene_key)


def ordered_scripts_for_context(
    context: ProjectContext, hotspot_limit: int, pinned_scripts: Optional[List[str]] = None
) -> List[ScriptInfo]:
    scripts_by_path = {script.path: script for script in context.scripts}
    ordered: List[ScriptInfo] = []
    seen = set()

    def add_path(path: str) -> None:
        script = scripts_by_path.get(path)
        if script and script.path not in seen:
            seen.add(script.path)
            ordered.append(script)

    for autoload in context.autoloads:
        add_path(autoload.path)

    for path in pinned_scripts or []:
        add_path(path)

    for scene in ordered_scenes_for_context(context):
        if scene.path != context.main_scene:
            continue
        for node in scene.nodes:
            if node.script:
                add_path(node.script)
        break

    reference_counts = build_reference_counts(context)
    most_referenced = sorted(
        [script for script in context.scripts if reference_counts.get(script.path, 0) > 0],
        key=lambda script: reference_counts[script.path],
        reverse=True,
    )
    for script in most_referenced[:hotspot_limit]:
        add_path(script.path)

    largest_scripts = sorted(context.scripts, key=lambda script: script.line_count, reverse=True)
    for script in largest_scripts[:hotspot_limit]:
        add_path(script.path)

    function_heavy_scripts = sorted(
        [script for script in context.scripts if script.functions],
        key=lambda script: (len(script.functions), script.line_count),
        reverse=True,
    )
    for script in function_heavy_scripts[:hotspot_limit]:
        add_path(script.path)

    for scene in ordered_scenes_for_context(context)[:hotspot_limit]:
        for node in scene.nodes:
            if node.script:
                add_path(node.script)

    for script in sorted(context.scripts, key=lambda script: script.path.lower()):
        add_path(script.path)

    return ordered


def generate_markdown(context: ProjectContext, level: str = "medium") -> str:
    limits = level_limits(level)
    item_limit = limits["items"]
    node_limit = limits["nodes"]
    function_limit = limits["functions"]
    detail_limit = limits["details"]
    hotspot_limit = limits["hotspots"] or 10

    lines: List[str] = []
    lines.append("# AI Context")
    lines.append("")
    lines.append(f"- Project: {context.project_name or context.root.name}")
    lines.append(f"- Root: `{context.root}`")
    lines.append(f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- Level: {level}")
    lines.append("")

    lines.append("## Project Overview")
    lines.append("")
    lines.append(f"- Main Scene: `{context.main_scene or 'not found'}`")
    if context.autoloads:
        lines.append("- Autoloads:")
        for autoload in context.autoloads:
            marker = " (singleton)" if autoload.singleton else ""
            lines.append(f"  - `{autoload.name}` -> `{autoload.path}`{marker}")
    else:
        lines.append("- Autoloads: none found")
    lines.append("")

    lines.extend(render_hotspots(context, hotspot_limit))

    lines.append("## Scenes")
    lines.append("")
    if context.scenes:
        ordered_scenes = ordered_scenes_for_context(context)
        for scene in ordered_scenes[: item_limit or len(ordered_scenes)]:
            lines.append(f"### `{scene.path}`")
            if scene.root_type:
                lines.append(f"- Root Type: `{scene.root_type}`")
            script_nodes = [node for node in scene.nodes if node.script]
            instanced_nodes = [node for node in scene.nodes if node.instance]
            lines.append(f"- Nodes: {len(scene.nodes)}")
            if script_nodes:
                lines.append("- Attached Scripts:")
                for node in script_nodes[: detail_limit or len(script_nodes)]:
                    lines.append(f"  - `{node.name}` -> `{node.script}`")
            if instanced_nodes and level != "short":
                lines.append("- Instanced Scenes/Resources:")
                for node in instanced_nodes[: detail_limit or len(instanced_nodes)]:
                    lines.append(f"  - `{node.name}` -> `{node.instance}`")
            if level != "short" and scene.nodes:
                lines.append("- Node Tree:")
                for node in scene.nodes[: node_limit or len(scene.nodes)]:
                    parent = f" parent=`{node.parent}`" if node.parent else ""
                    node_type = node.type_name or "unknown"
                    lines.append(f"  - `{node.name}` ({node_type}){parent}")
            if scene.connections:
                lines.append("- Signal Connections:")
                for connection in scene.connections[: detail_limit or len(scene.connections)]:
                    target = "self" if connection.to_node == "." else connection.to_node
                    lines.append(
                        f"  - `{connection.signal}`: `{connection.from_node}` -> "
                        f"`{target}.{connection.method}()`"
                    )
            lines.append("")
        if item_limit and len(context.scenes) > item_limit:
            lines.append(f"...and {len(context.scenes) - item_limit} more scenes")
            lines.append("")
    else:
        lines.append("No `.tscn` files found.")
        lines.append("")

    lines.append("## Scripts")
    lines.append("")
    if context.scripts:
        pinned_scripts = get_pinned_scripts(context.root)
        ordered_scripts = ordered_scripts_for_context(context, hotspot_limit, pinned_scripts)
        lines.append(
            "Scripts are ordered by autoloads, main scene, size hotspots, "
            "function hotspots, important scenes, then path."
        )
        lines.append("")
        for script in ordered_scripts[: item_limit or len(ordered_scripts)]:
            title_bits = [f"`{script.path}`"]
            if script.class_name:
                title_bits.append(f"class `{script.class_name}`")
            if script.extends:
                title_bits.append(f"extends `{script.extends}`")
            lines.append(f"### {' - '.join(title_bits)}")
            if script.signals:
                lines.append("- Signals:")
                for signal in cap_list(script.signals, detail_limit):
                    lines.append(f"  - `{signal}`")
            if script.exports:
                lines.append("- Exports:")
                for export in cap_list(script.exports, detail_limit):
                    lines.append(f"  - `{export}`")
            if script.functions:
                lines.append("- Functions:")
                for func in cap_list(script.functions, function_limit):
                    lines.append(f"  - `{func}`")
            if script.dependencies:
                lines.append("- Dependencies:")
                for dependency in cap_list(script.dependencies, detail_limit):
                    lines.append(f"  - `{dependency}`")
            if not any([script.signals, script.exports, script.functions, script.dependencies]):
                lines.append("- No public structure found.")
            lines.append("")
        if item_limit and len(context.scripts) > item_limit:
            lines.append(f"...and {len(context.scripts) - item_limit} more scripts")
            lines.append("")
    else:
        lines.append("No `.gd` files found.")
        lines.append("")

    lines.append("## Data")
    lines.append("")
    if context.json_files:
        lines.append("### JSON")
        for data in context.json_files[: item_limit or len(context.json_files)]:
            lines.append(f"- `{data.path}`: {data.summary}")
            if data.keys:
                keys = ", ".join(f"`{key}`" for key in cap_list(data.keys, detail_limit))
                lines.append(f"  - keys: {keys}")
        lines.append("")
    if context.resources:
        lines.append("### Resources")
        for resource in context.resources[: item_limit or len(context.resources)]:
            details = []
            if resource.resource_type:
                details.append(f"type `{resource.resource_type}`")
            if resource.script_class:
                details.append(f"script_class `{resource.script_class}`")
            suffix = " - " + ", ".join(details) if details else ""
            lines.append(f"- `{resource.path}`{suffix}")
            if resource.ext_resources and level != "short":
                for dependency in cap_list(resource.ext_resources, detail_limit):
                    lines.append(f"  - uses `{dependency}`")
        lines.append("")
    if not context.json_files and not context.resources:
        lines.append("No `.json`, `.tres`, or `.res` files found.")
        lines.append("")

    lines.append("## Signals")
    lines.append("")
    signals = collect_signals(context)
    if signals:
        for signal in cap_list(signals, item_limit):
            lines.append(f"- `{signal}`")
    else:
        lines.append("No signals found.")
    lines.append("")

    lines.append("## Signal Catalog")
    lines.append("")
    signal_limit = limits["signals"]
    scripts_with_signal_activity = [
        script for script in context.scripts if script.signals or script.emits or script.connects
    ]
    if scripts_with_signal_activity:
        shown = scripts_with_signal_activity[: signal_limit or len(scripts_with_signal_activity)]
        for script in shown:
            lines.append(f"### `{script.path}`")
            if script.signals:
                declared = ", ".join(f"`{name}`" for name in cap_list(script.signals, detail_limit))
                lines.append(f"- Declares: {declared}")
            if script.emits:
                emitted = ", ".join(f"`{name}`" for name in cap_list(script.emits, detail_limit))
                lines.append(f"- Emits: {emitted}")
            if script.connects:
                connected = ", ".join(f"`{name}`" for name in cap_list(script.connects, detail_limit))
                lines.append(f"- Connects: {connected}")
            lines.append("")
        if signal_limit and len(scripts_with_signal_activity) > signal_limit:
            lines.append(f"...and {len(scripts_with_signal_activity) - signal_limit} more scripts")
            lines.append("")
    else:
        lines.append("No signal declarations, emissions, or string-literal connects found.")
        lines.append("")

    if level != "short":
        graph = build_mermaid_graph(context, item_limit)
        if graph:
            lines.append("## Dependency Graph")
            lines.append("")
            lines.append("```mermaid")
            lines.extend(graph)
            lines.append("```")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def balance_limit_for(level: str) -> Optional[int]:
    if level == "short":
        return 30
    if level == "medium":
        return 80
    return None


def first_numeric_value(value: str) -> Optional[float]:
    match = NUMERIC_RE.search(value)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def entry_table(lines: List[str], entries: List[BalanceEntry], limit: Optional[int]) -> None:
    shown = entries if limit is None else entries[:limit]
    lines.append("| File | Line | Name | Value |")
    lines.append("|---|---:|---|---|")
    for entry in shown:
        line_label = entry.line if entry.line else "-"
        lines.append(
            f"| `{md_cell(entry.path)}` | {line_label} | `{md_cell(entry.name)}` | "
            f"`{md_cell(entry.value)}` |"
        )
    if limit is not None and len(entries) > limit:
        lines.append(f"| ...and {len(entries) - limit} more |  |  |  |")
    lines.append("")


def generate_balance_markdown(
    context: ProjectContext,
    entries: List[BalanceEntry],
    categories: BalanceCategories,
    level: str = "medium",
) -> str:
    limit = balance_limit_for(level)
    lines: List[str] = []
    lines.append("# Balance Context")
    lines.append("")
    lines.append(f"- Project: {context.project_name or context.root.name}")
    lines.append(f"- Root: `{context.root}`")
    lines.append(f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- Level: {level}")
    lines.append(f"- Entries: {len(entries)}")
    lines.append("")

    if not entries:
        lines.append("No balance-looking numeric values found.")
        return "\n".join(lines).rstrip() + "\n"

    file_counts: Dict[str, int] = {}
    file_categories: Dict[str, set] = {}
    for entry in entries:
        file_counts[entry.path] = file_counts.get(entry.path, 0) + 1
        file_categories.setdefault(entry.path, set()).add(entry.category)

    lines.append("## Numeric Hotspots")
    lines.append("")
    lines.append("| File | Entries | Categories |")
    lines.append("|---|---:|---|")
    for path, count in sorted(file_counts.items(), key=lambda item: item[1], reverse=True)[:20]:
        category_labels = ", ".join(sorted(file_categories.get(path, set())))
        lines.append(f"| `{md_cell(path)}` | {count} | {md_cell(category_labels)} |")
    lines.append("")

    player_entries = [entry for entry in entries if entry.path == "res://scripts/player.gd"]
    if player_entries:
        lines.append("## Player / Core")
        lines.append("")
        entry_table(lines, player_entries, limit)

    enemy_entries = []
    for entry in entries:
        lower_path = entry.path.lower()
        file_name = lower_path.rsplit("/", 1)[-1]
        if (
            "/enemies/" in lower_path
            or file_name.startswith("boss_")
            or file_name.startswith("elite_")
            or "_king" in file_name
            or "_queen" in file_name
            or "matriarch" in file_name
        ):
            enemy_entries.append(entry)
    if enemy_entries:
        lines.append("## Enemy / Boss Values")
        lines.append("")
        entry_table(lines, enemy_entries, limit)

    equipment_entries = [
        entry
        for entry in entries
        if "/data/equipment/" in entry.path or "equipment" in entry.name.lower()
    ]
    if equipment_entries:
        lines.append("## Equipment Values")
        lines.append("")
        entry_table(lines, equipment_entries, limit)

    lines.append("## Categories")
    lines.append("")
    for category, _keywords in categories:
        category_entries = [entry for entry in entries if entry.category == category]
        if not category_entries:
            continue
        lines.append(f"### {category}")
        lines.append("")
        entry_table(lines, category_entries, limit)

    numeric_entries = []
    for entry in entries:
        numeric_value = first_numeric_value(entry.value)
        if numeric_value is not None:
            numeric_entries.append((abs(numeric_value), numeric_value, entry))
    numeric_entries.sort(key=lambda item: item[0], reverse=True)
    if numeric_entries:
        lines.append("## Largest Numeric Values")
        lines.append("")
        lines.append("| File | Line | Name | Value | Category |")
        lines.append("|---|---:|---|---:|---|")
        for _abs_value, numeric_value, entry in numeric_entries[:20]:
            line_label = entry.line if entry.line else "-"
            lines.append(
                f"| `{md_cell(entry.path)}` | {line_label} | `{md_cell(entry.name)}` | "
                f"{numeric_value:g} | {md_cell(entry.category)} |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_hotspots(context: ProjectContext, limit: int) -> List[str]:
    lines: List[str] = []
    largest_scripts = sorted(context.scripts, key=lambda script: script.line_count, reverse=True)
    function_heavy_scripts = sorted(
        [script for script in context.scripts if script.functions],
        key=lambda script: (len(script.functions), script.line_count),
        reverse=True,
    )
    largest_scenes = sorted(context.scenes, key=lambda scene: len(scene.nodes), reverse=True)
    connected_scenes = sorted(
        [scene for scene in context.scenes if scene.connections],
        key=lambda scene: (len(scene.connections), len(scene.nodes)),
        reverse=True,
    )

    if not any([largest_scripts, largest_scenes]):
        return lines

    lines.append("## Hotspots")
    lines.append("")

    if largest_scripts:
        lines.append("### Largest Scripts")
        lines.append("")
        lines.append("| Script | Lines | Functions | Signals | Exports |")
        lines.append("|---|---:|---:|---:|---:|")
        for script in largest_scripts[:limit]:
            lines.append(
                f"| `{script.path}` | {script.line_count} | {len(script.functions)} | "
                f"{len(script.signals)} | {len(script.exports)} |"
            )
        lines.append("")

        if function_heavy_scripts:
            lines.append("### Most Functions")
            lines.append("")
            lines.append("| Script | Functions | Lines |")
            lines.append("|---|---:|---:|")
            for script in function_heavy_scripts[:limit]:
                lines.append(f"| `{script.path}` | {len(script.functions)} | {script.line_count} |")
            lines.append("")

    if largest_scenes:
        lines.append("### Largest Scenes")
        lines.append("")
        lines.append("| Scene | Nodes | Attached Scripts | Signal Connections |")
        lines.append("|---|---:|---:|---:|")
        for scene in largest_scenes[:limit]:
            lines.append(
                f"| `{scene.path}` | {len(scene.nodes)} | {count_attached_scripts(scene)} | "
                f"{len(scene.connections)} |"
            )
        lines.append("")

        if connected_scenes:
            lines.append("### Most Connected Scenes")
            lines.append("")
            lines.append("| Scene | Signal Connections | Nodes |")
            lines.append("|---|---:|---:|")
            for scene in connected_scenes[:limit]:
                lines.append(f"| `{scene.path}` | {len(scene.connections)} | {len(scene.nodes)} |")
            lines.append("")

    return lines


def collect_signals(context: ProjectContext) -> List[str]:
    signals: List[str] = []
    for script in context.scripts:
        signals.extend(script.signals)
    for scene in context.scenes:
        signals.extend(connection.signal for connection in scene.connections if connection.signal)
    return unique_preserve(signals)


def graph_id(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", value)
    if cleaned and cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return cleaned or "node"


def build_mermaid_graph(context: ProjectContext, limit: Optional[int]) -> List[str]:
    edges: List[Tuple[str, str]] = []

    for scene in context.scenes:
        for node in scene.nodes:
            if node.script:
                edges.append((scene.path, node.script))
            if node.instance:
                edges.append((scene.path, node.instance))

    for script in context.scripts:
        for dependency in script.dependencies:
            edges.append((script.path, dependency))

    unique_edges = []
    seen = set()
    for source, target in edges:
        key = (source, target)
        if key not in seen:
            seen.add(key)
            unique_edges.append(key)

    if limit is not None:
        unique_edges = unique_edges[:limit]

    if not unique_edges:
        return []

    graph_lines = ["graph TD"]
    labels: Dict[str, str] = {}

    for source, target in unique_edges:
        source_id = graph_id(source)
        target_id = graph_id(target)
        labels[source_id] = source
        labels[target_id] = target
        graph_lines.append(f'  {source_id}["{source}"] --> {target_id}["{target}"]')

    return graph_lines


def balance_output_path(output_file: Path) -> Path:
    return output_file.with_name("BALANCE_CONTEXT.md")


def write_outputs(
    project_dir: Path,
    output_file: Path,
    level: str,
    output_mode: str,
    log: Callable[[str], None],
) -> List[Path]:
    if not (project_dir / "project.godot").exists():
        raise FileNotFoundError("project.godot が見つからないにゃん")

    log("project.godot を確認")
    context = scan_project(project_dir, log=log)
    log(f"Scenes: {len(context.scenes)} / Scripts: {len(context.scripts)}")

    written: List[Path] = []
    context_file = output_file
    if output_mode == "both" and output_file.name.lower() == "balance_context.md":
        context_file = output_file.with_name("AI_CONTEXT.md")

    if output_mode in {"context", "both"}:
        markdown = generate_markdown(context, level=level)
        context_file.parent.mkdir(parents=True, exist_ok=True)
        context_file.write_text(markdown, encoding="utf-8")
        written.append(context_file)
        log(f"出力完了: {context_file}")

    if output_mode in {"balance", "both"}:
        balance_file = output_file if output_mode == "balance" else balance_output_path(context_file)
        categories = build_balance_categories(project_dir, log=log)
        entries = collect_balance_entries(project_dir, categories, log=log)
        markdown = generate_balance_markdown(context, entries, categories, level=level)
        balance_file.parent.mkdir(parents=True, exist_ok=True)
        balance_file.write_text(markdown, encoding="utf-8")
        written.append(balance_file)
        log(f"出力完了: {balance_file}")

    return written


def write_context(project_dir: Path, output_file: Path, level: str, log: Callable[[str], None]) -> None:
    write_outputs(project_dir, output_file, level, "context", log)


class DistillerApp(ttk.Frame):
    def __init__(self, root: tk.Tk) -> None:
        super().__init__(root, padding=16)
        self.root = root
        self.project_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.level_var = tk.StringVar(value="medium")
        self.output_mode_var = tk.StringVar(value="context")
        self.status_var = tk.StringVar(value="Godotプロジェクトフォルダを選んでにゃん")
        self.log_queue: "queue.Queue[Tuple[str, str]]" = queue.Queue()
        self.last_output: Optional[Path] = None
        self.worker: Optional[threading.Thread] = None

        self.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(7, weight=1)

        self.create_widgets()
        self.after(100, self.poll_log_queue)

    def create_widgets(self) -> None:
        title = ttk.Label(self, text=APP_TITLE, font=("", 16, "bold"))
        title.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        ttk.Label(self, text="Godotプロジェクト").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(self, textvariable=self.project_var).grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Button(self, text="選択...", command=self.choose_project).grid(row=1, column=2, sticky="ew")

        ttk.Label(self, text="出力ファイル").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(self, textvariable=self.output_var).grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Button(self, text="保存先...", command=self.choose_output).grid(row=2, column=2, sticky="ew")

        ttk.Label(self, text="出力レベル").grid(row=3, column=0, sticky="w", pady=4)
        level_frame = ttk.Frame(self)
        level_frame.grid(row=3, column=1, columnspan=2, sticky="w", padx=8)
        for value, label in (
            ("short", "Short"),
            ("medium", "Medium"),
            ("full", "Full"),
        ):
            ttk.Radiobutton(level_frame, text=label, value=value, variable=self.level_var).pack(
                side="left", padx=(0, 12)
            )

        ttk.Label(self, text="出力タイプ").grid(row=4, column=0, sticky="w", pady=4)
        mode_frame = ttk.Frame(self)
        mode_frame.grid(row=4, column=1, columnspan=2, sticky="w", padx=8)
        for value, label in (
            ("context", "Project Context"),
            ("balance", "Balance Context"),
            ("both", "Both"),
        ):
            ttk.Radiobutton(
                mode_frame,
                text=label,
                value=value,
                variable=self.output_mode_var,
                command=self.output_mode_changed,
            ).pack(side="left", padx=(0, 12))

        button_frame = ttk.Frame(self)
        button_frame.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(12, 8))
        button_frame.columnconfigure(0, weight=1)
        self.generate_button = ttk.Button(
            button_frame,
            text="Context を生成",
            command=self.start_generation,
        )
        self.generate_button.grid(row=0, column=0, sticky="ew")
        self.open_button = ttk.Button(
            button_frame,
            text="出力先を開く",
            command=self.open_output_folder,
            state="disabled",
        )
        self.open_button.grid(row=0, column=1, padx=(8, 0))

        ttk.Label(self, textvariable=self.status_var).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )

        self.log_text = tk.Text(self, height=14, wrap="word")
        self.log_text.grid(row=7, column=0, columnspan=3, sticky="nsew")
        self.log_text.configure(state="disabled")

    def default_output_path(self, project_dir: Path) -> Path:
        if self.output_mode_var.get() == "balance":
            return project_dir / "BALANCE_CONTEXT.md"
        return project_dir / "AI_CONTEXT.md"

    def output_mode_changed(self) -> None:
        project_text = self.project_var.get().strip()
        if not project_text:
            return

        current = Path(self.output_var.get()) if self.output_var.get().strip() else None
        project_dir = Path(project_text)
        default_names = {"AI_CONTEXT.md", "BALANCE_CONTEXT.md"}
        if current is None or current.name in default_names:
            self.output_var.set(str(self.default_output_path(project_dir)))

    def choose_project(self) -> None:
        folder = filedialog.askdirectory(title="Godotプロジェクトフォルダを選択")
        if not folder:
            return

        project_dir = Path(folder)
        self.project_var.set(str(project_dir))
        self.output_var.set(str(self.default_output_path(project_dir)))
        if not (project_dir / "project.godot").exists():
            self.status_var.set("project.godot が見つからないかも。フォルダを確認してにゃん")
        else:
            self.status_var.set("準備OKだじぇ")

    def choose_output(self) -> None:
        initial_dir = self.project_var.get() or os.getcwd()
        initial_file = "BALANCE_CONTEXT.md" if self.output_mode_var.get() == "balance" else "AI_CONTEXT.md"
        filename = filedialog.asksaveasfilename(
            title="AI_CONTEXT.md の保存先",
            defaultextension=".md",
            initialdir=initial_dir,
            initialfile=initial_file,
            filetypes=(("Markdown", "*.md"), ("All files", "*.*")),
        )
        if filename:
            self.output_var.set(filename)

    def start_generation(self) -> None:
        if self.worker and self.worker.is_alive():
            return

        project_text = self.project_var.get().strip()
        output_text = self.output_var.get().strip()
        if not project_text:
            messagebox.showwarning(APP_TITLE, "Godotプロジェクトフォルダを選んでにゃん")
            return
        if not output_text:
            messagebox.showwarning(APP_TITLE, "出力ファイルを指定してにゃん")
            return

        project_dir = Path(project_text)
        output_file = Path(output_text)
        level = self.level_var.get()
        output_mode = self.output_mode_var.get()

        self.clear_log()
        self.append_log("生成開始")
        self.status_var.set("解析中...")
        self.generate_button.configure(state="disabled")
        self.open_button.configure(state="disabled")

        self.worker = threading.Thread(
            target=self.run_generation,
            args=(project_dir, output_file, level, output_mode),
            daemon=True,
        )
        self.worker.start()

    def run_generation(
        self,
        project_dir: Path,
        output_file: Path,
        level: str,
        output_mode: str,
    ) -> None:
        try:
            written = write_outputs(
                project_dir=project_dir,
                output_file=output_file,
                level=level,
                output_mode=output_mode,
                log=lambda message: self.log_queue.put(("log", message)),
            )
        except Exception:
            self.log_queue.put(("error", traceback.format_exc()))
        else:
            self.log_queue.put(("done", "\n".join(str(path) for path in written)))

    def poll_log_queue(self) -> None:
        try:
            while True:
                kind, message = self.log_queue.get_nowait()
                if kind == "log":
                    self.append_log(message)
                elif kind == "error":
                    self.append_log(message)
                    self.status_var.set("失敗したにゃん。ログを見て確認してじぇ")
                    self.generate_button.configure(state="normal")
                    messagebox.showerror(APP_TITLE, "生成に失敗したにゃん。ログを確認してじぇ")
                elif kind == "done":
                    paths = [Path(path) for path in message.splitlines() if path.strip()]
                    self.last_output = paths[0] if paths else None
                    self.append_log("完了")
                    self.status_var.set("出力できたじぇ")
                    self.generate_button.configure(state="normal")
                    self.open_button.configure(state="normal")
        except queue.Empty:
            pass
        self.after(100, self.poll_log_queue)

    def append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def open_output_folder(self) -> None:
        output = self.last_output or Path(self.output_var.get())
        target = output.parent if output.suffix else output
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"フォルダを開けなかったにゃん: {exc}")


def run_gui() -> None:
    root = tk.Tk()
    root.title(APP_TITLE)
    root.geometry("760x520")
    root.minsize(640, 420)
    try:
        root.iconbitmap(default="")
    except Exception:
        pass
    DistillerApp(root)
    root.mainloop()


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate AI context files for a Godot project.")
    parser.add_argument("project", nargs="?", help="Godot project folder")
    parser.add_argument("-o", "--output", help="Output markdown path")
    parser.add_argument(
        "--mode",
        choices=("context", "balance", "both"),
        default="context",
        help="Output mode",
    )
    parser.add_argument(
        "--level",
        choices=("short", "medium", "full"),
        default="medium",
        help="Context detail level",
    )
    parser.add_argument("--gui", action="store_true", help="Open GUI")
    return parser.parse_args(argv)


def main(argv: List[str]) -> int:
    args = parse_args(argv)
    if args.gui or not args.project:
        run_gui()
        return 0

    project_dir = Path(args.project)
    if args.output:
        output_file = Path(args.output)
    else:
        output_file = project_dir / ("BALANCE_CONTEXT.md" if args.mode == "balance" else "AI_CONTEXT.md")
    write_outputs(project_dir, output_file, args.level, args.mode, log=print)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
