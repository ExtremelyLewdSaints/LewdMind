"""LewdMind documents. Schema id: lewdmind/2.

One JSON file per map. The file stem and the ``id`` field match.
Version 1 maps still load. Saves write version 2.
Unknown keys are rejected so a hand edit cannot silently change shape.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = "lewdmind/2"
SCHEMA_V1 = "lewdmind/1"
SCHEMA_LIBRARY = "lewdmind-library/1"
LIBRARY_NAME = "_library.json"
PRESETS = (
    "lilith",
    "vesper",
    "vira",
    "nyx",
    "viora",
    "crimson",
    "gold",
    "amber",
    "ice",
    "rose",
)
HEX_COLOR = re.compile(r"^#[0-9a-f]{6}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SUFFIX_RE = re.compile(r"\.[a-z0-9]{1,8}")
MAX_TEXT = 400
MAX_LINK = 500
MAX_LINES = 12
MAX_TITLE = 80
MAX_FOLDER = 40
MAX_NODES = 400
MAX_FILES = 20
MAX_NAME = 120
MAX_BYTES = 1_500_000
MAX_FILE_BYTES = 25 * 1024 * 1024
COORD_LIMIT = 20_000
JST = timezone(timedelta(hours=9))

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_PATH = ROOT / "examples" / "legion.json"

TOP_FIELDS = {"schema", "id", "title", "updated", "viewport", "nodes"}
NODE_FIELDS = {"id", "text", "x", "y", "color", "parent", "files", "link"}
NODE_REQUIRED = NODE_FIELDS - {"files", "link"}
FILE_FIELDS = {"id", "name", "stored", "bytes"}
VIEW_FIELDS = {"x", "y", "zoom"}

MAPS_README = """# LewdMind maps

One JSON file per map. The file name is `{id}.json` and the `id` field inside must match.

Schema: `lewdmind/2`. Version 1 files still open. Colors: a preset name, or `#rrggbb`.
`parent` is another node id, or `null` for a root. Do not make cycles.
Each node has `files`: `{id, name, stored, bytes}`. Bytes live in `files/{map}/{node}/`.
`link` is optional. An empty string means no link. A set link is an `obsidian://` URI.

Folders are `_library.json` (`lewdmind-library/1`), not a map.
A folder `parent` is another folder id, or `null` for a top shelf. Do not make cycles.

App and field rules: `~/projects/lewdmind/README.md`
"""


class MapError(ValueError):
    """A map document or edit broke the schema."""


class Conflict(Exception):
    """The map file changed after this copy was loaded."""


def maps_dir() -> Path:
    raw = os.environ.get("LEWDMIND_MAPS")
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / "obsidian-vault" / "VioraTask" / "MindMaps").resolve()


def now_iso() -> str:
    return datetime.now(JST).strftime("%Y-%m-%dT%H:%M:%S+09:00")


def check_id(value: object, label: str = "id") -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise MapError(f"{label} must match {ID_RE.pattern}")
    return value


def _number(value: object, label: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MapError(f"{label} must be a number")
    number = float(value)
    if not math.isfinite(number) or number < low or number > high:
        raise MapError(f"{label} is out of range")
    return number


def _clean_line(value: object, label: str, limit: int, allow_empty: bool) -> str:
    if not isinstance(value, str):
        raise MapError(f"{label} must be a string")
    text = " ".join(value.split())
    if len(text) > limit or (not text and not allow_empty):
        raise MapError(f"{label} must be 1..{limit} characters" if not allow_empty else f"{label} is too long")
    return text


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        raise MapError("text must be a string")
    raw = value.replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in raw.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    text = "\n".join(lines)
    if len(text) > MAX_TEXT:
        raise MapError("text is too long")
    if len(lines) > MAX_LINES:
        raise MapError(f"text must be 1..{MAX_LINES} lines")
    return text


def empty_map(map_id: str, title: str) -> dict:
    map_id = check_id(map_id, "map id")
    title = _clean_line(title, "title", MAX_TITLE, allow_empty=False)
    return {
        "schema": SCHEMA,
        "id": map_id,
        "title": title,
        "updated": now_iso(),
        "viewport": {"x": 0, "y": 0, "zoom": 1},
        "nodes": [
            {
                "id": "root",
                "text": title,
                "x": 0,
                "y": 0,
                "color": "viora",
                "parent": None,
                "files": [],
            }
        ],
    }


def validate(doc: object) -> dict:
    if not isinstance(doc, dict):
        raise MapError("map must be an object")
    extra = set(doc) - TOP_FIELDS
    if extra:
        raise MapError(f"unknown map fields: {', '.join(sorted(extra))}")
    missing = TOP_FIELDS - set(doc)
    if missing:
        raise MapError(f"missing map fields: {', '.join(sorted(missing))}")
    if doc["schema"] not in {SCHEMA, SCHEMA_V1}:
        raise MapError(f"schema must be {SCHEMA}")
    map_id = check_id(doc["id"], "map id")
    title = _clean_line(doc["title"], "title", MAX_TITLE, allow_empty=False)
    updated = doc["updated"]
    if not isinstance(updated, str) or not updated.strip() or len(updated) > 40:
        raise MapError("updated must be a short timestamp string")

    view = doc["viewport"]
    if not isinstance(view, dict):
        raise MapError("viewport must be an object")
    if set(view) != VIEW_FIELDS:
        raise MapError("viewport must contain x, y, and zoom")
    viewport = {
        "x": _number(view["x"], "viewport.x", -100_000, 100_000),
        "y": _number(view["y"], "viewport.y", -100_000, 100_000),
        "zoom": _number(view["zoom"], "viewport.zoom", 0.2, 4),
    }

    raw_nodes = doc["nodes"]
    if not isinstance(raw_nodes, list) or not raw_nodes or len(raw_nodes) > MAX_NODES:
        raise MapError(f"nodes must be a list of 1..{MAX_NODES}")
    nodes = [_node(item, map_id) for item in raw_nodes]
    ids = [node["id"] for node in nodes]
    if len(ids) != len(set(ids)):
        raise MapError("node ids must be unique")
    known = set(ids)
    by_id = {node["id"]: node for node in nodes}
    for node in nodes:
        parent = node["parent"]
        if parent is not None and parent not in known:
            raise MapError(f"node {node['id']} points at missing parent {parent}")
        seen: set[str] = set()
        cursor: str | None = node["id"]
        while cursor is not None:
            if cursor in seen:
                raise MapError(f"cycle at node {node['id']}")
            seen.add(cursor)
            cursor = by_id[cursor]["parent"]

    return {
        "schema": SCHEMA,
        "id": map_id,
        "title": title,
        "updated": updated.strip(),
        "viewport": viewport,
        "nodes": nodes,
    }


def normalize_color(value: object) -> str:
    if isinstance(value, str) and value in PRESETS:
        return value
    if isinstance(value, str) and HEX_COLOR.fullmatch(value.lower()):
        return value.lower()
    names = ", ".join(PRESETS)
    raise MapError(f"color must be one of: {names}, or #rrggbb")


def display_name(value: object) -> str:
    if not isinstance(value, str):
        raise MapError("file name must be a string")
    name = value.replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in {'"', "\n", "\r"})
    name = name.strip()
    if not name or name in {".", ".."} or len(name) > MAX_NAME:
        raise MapError("file name must be 1..120 characters")
    return name


def file_suffix(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if SUFFIX_RE.fullmatch(suffix):
        return suffix
    return ""


def _file_record(item: object, map_id: str, node_id: str) -> dict:
    if not isinstance(item, dict):
        raise MapError("file must be an object")
    if set(item) != FILE_FIELDS:
        raise MapError("file must contain id, name, stored, and bytes")
    file_id = check_id(item["id"], "file id")
    name = display_name(item["name"])
    stored = item["stored"]
    expected = f"{map_id}/{node_id}/{file_id}{file_suffix(name)}"
    if not isinstance(stored, str) or stored != expected:
        raise MapError("stored path does not match the file id")
    size = item["bytes"]
    if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > MAX_FILE_BYTES:
        raise MapError("bytes is out of range")
    return {"id": file_id, "name": name, "stored": stored, "bytes": size}


def normalize_link(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise MapError("link must be an obsidian URI")
    link = value.strip()
    if not link:
        return ""
    if len(link) > MAX_LINK or any(char.isspace() for char in link):
        raise MapError("link must be an obsidian URI")
    if not link.startswith("obsidian://"):
        raise MapError("link must start with obsidian://")
    return link


def _node(item: object, map_id: str) -> dict:
    if not isinstance(item, dict):
        raise MapError("node must be an object")
    extra = set(item) - NODE_FIELDS
    if extra:
        raise MapError(f"unknown node fields: {', '.join(sorted(extra))}")
    missing = NODE_REQUIRED - set(item)
    if missing:
        raise MapError(f"missing node fields: {', '.join(sorted(missing))}")
    parent = item["parent"]
    if parent is not None:
        parent = check_id(parent, "parent")
    color = normalize_color(item["color"])
    node_id = check_id(item["id"], "node id")
    raw_files = item.get("files", [])
    if not isinstance(raw_files, list) or len(raw_files) > MAX_FILES:
        raise MapError(f"files must be a list of 0..{MAX_FILES}")
    files = [_file_record(entry, map_id, node_id) for entry in raw_files]
    if len({entry["id"] for entry in files}) != len(files):
        raise MapError("file ids must be unique on a node")
    return {
        "id": node_id,
        "text": _clean_text(item["text"]),
        "x": _number(item["x"], "x", -COORD_LIMIT, COORD_LIMIT),
        "y": _number(item["y"], "y", -COORD_LIMIT, COORD_LIMIT),
        "color": color,
        "parent": parent,
        "files": files,
        "link": normalize_link(item.get("link", "")),
    }


def _map_path(map_id: str, directory: Path | None) -> Path:
    check_id(map_id, "map id")
    folder = directory or maps_dir()
    return folder / f"{map_id}.json"


def file_revision(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def map_revision(map_id: str, directory: Path | None = None) -> str:
    path = _map_path(map_id, directory)
    if not path.is_file():
        raise FileNotFoundError(map_id)
    return file_revision(path)


def _reject_stale(path: Path, doc: dict, base: str | None) -> None:
    message = "map changed on disk; reload before saving"
    if base is not None:
        if base != file_revision(path):
            raise Conflict(message)
        return
    try:
        on_disk = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Conflict(message) from exc
    if not isinstance(on_disk, dict) or on_disk.get("updated") != doc.get("updated"):
        raise Conflict(message)


def load_map(map_id: str, directory: Path | None = None) -> dict:
    path = _map_path(map_id, directory)
    if not path.is_file():
        raise FileNotFoundError(map_id)
    raw = path.read_text(encoding="utf-8")
    if len(raw.encode("utf-8")) > MAX_BYTES:
        raise MapError("file too large")
    doc = validate(json.loads(raw))
    if doc["id"] != map_id:
        raise MapError("id does not match file name")
    return doc


def save_map(doc: dict, directory: Path | None = None, base: str | None = None) -> dict:
    folder = directory or maps_dir()
    folder.mkdir(parents=True, exist_ok=True)
    clean = validate(doc)
    path = _map_path(clean["id"], folder)
    if path.is_file():
        _reject_stale(path, clean, base)
    clean["updated"] = now_iso()
    payload = json.dumps(clean, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".lewdmind-", suffix=".json", dir=folder)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    sweep_files(clean, folder)
    return clean


def list_maps(directory: Path | None = None) -> list[dict]:
    folder = directory or maps_dir()
    if not folder.is_dir():
        return []
    rows = []
    for path in folder.glob("*.json"):
        if not ID_RE.fullmatch(path.stem):
            continue
        try:
            doc = load_map(path.stem, folder)
        except (OSError, MapError, json.JSONDecodeError) as exc:
            rows.append({"id": path.stem, "title": path.stem, "updated": "", "error": str(exc)})
            continue
        rows.append({"id": doc["id"], "title": doc["title"], "updated": doc["updated"]})
    rows.sort(key=lambda row: (row.get("updated") or "", row["id"]), reverse=True)
    return rows


def create_map(map_id: str, title: str, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = _map_path(map_id, folder)
    if path.exists():
        raise MapError("map already exists")
    return save_map(empty_map(map_id, title), folder)


def delete_map(map_id: str, directory: Path | None = None) -> None:
    folder = directory or maps_dir()
    path = _map_path(map_id, folder)
    if not path.is_file():
        raise FileNotFoundError(map_id)
    path.unlink()
    remove_map_files(map_id, folder)
    catalog = load_catalog(folder)
    if map_id in catalog["placement"]:
        catalog["placement"].pop(map_id, None)
        save_catalog(catalog, folder)


def fresh_node_id(doc: dict) -> str:
    existing = {node["id"] for node in doc["nodes"]}
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    for _ in range(30):
        node_id = "n" + "".join(secrets.choice(alphabet) for _ in range(6))
        if node_id not in existing:
            return node_id
    raise MapError("could not mint a node id")


def default_position(doc: dict, parent_id: str | None) -> tuple[float, float]:
    if parent_id is None:
        return 0.0, 0.0
    parent = next(node for node in doc["nodes"] if node["id"] == parent_id)
    count = sum(1 for node in doc["nodes"] if node["parent"] == parent_id)
    angle = -math.pi / 2 + count * 0.62
    return (
        round(parent["x"] + math.cos(angle) * 230, 2),
        round(parent["y"] + math.sin(angle) * 170, 2),
    )


def add_node(
    doc: dict,
    *,
    text: str,
    parent: str | None,
    color: str = "vesper",
    x: float | None = None,
    y: float | None = None,
    node_id: str | None = None,
) -> dict:
    if parent is not None and parent not in {node["id"] for node in doc["nodes"]}:
        raise MapError(f"unknown parent {parent}")
    if len(doc["nodes"]) >= MAX_NODES:
        raise MapError("too many nodes")
    if x is None or y is None:
        guessed_x, guessed_y = default_position(doc, parent)
        x = guessed_x if x is None else x
        y = guessed_y if y is None else y
    node = _node(
        {
            "id": node_id or fresh_node_id(doc),
            "text": text,
            "x": x,
            "y": y,
            "color": color,
            "parent": parent,
            "files": [],
        },
        doc["id"],
    )
    if any(item["id"] == node["id"] for item in doc["nodes"]):
        raise MapError(f"node id already used: {node['id']}")
    doc["nodes"].append(node)
    return validate(doc)


def delete_node(doc: dict, node_id: str) -> dict:
    check_id(node_id, "node id")
    target = next((node for node in doc["nodes"] if node["id"] == node_id), None)
    if target is None:
        raise MapError(f"unknown node {node_id}")
    if len(doc["nodes"]) == 1:
        raise MapError("cannot delete the last node")
    for node in doc["nodes"]:
        if node["parent"] == node_id:
            node["parent"] = target["parent"]
    doc["nodes"] = [node for node in doc["nodes"] if node["id"] != node_id]
    return validate(doc)


def set_text(doc: dict, node_id: str, text: str) -> dict:
    node = _require(doc, node_id)
    node["text"] = text
    return validate(doc)


def set_color(doc: dict, node_id: str, color: str) -> dict:
    node = _require(doc, node_id)
    node["color"] = color
    return validate(doc)


def set_parent(doc: dict, node_id: str, parent: str | None) -> dict:
    node = _require(doc, node_id)
    node["parent"] = parent
    return validate(doc)


def move_node(doc: dict, node_id: str, x: float, y: float) -> dict:
    node = _require(doc, node_id)
    node["x"] = x
    node["y"] = y
    return validate(doc)


def _require(doc: dict, node_id: str) -> dict:
    check_id(node_id, "node id")
    node = next((item for item in doc["nodes"] if item["id"] == node_id), None)
    if node is None:
        raise MapError(f"unknown node {node_id}")
    return node


def files_root(directory: Path) -> Path:
    return directory / "files"


def sweep_files(doc: dict, directory: Path) -> None:
    root = files_root(directory).resolve()
    map_root = (root / doc["id"]).resolve()
    if not map_root.is_relative_to(root):
        return
    referenced: set[Path] = set()
    for node in doc["nodes"]:
        for item in node["files"]:
            path = (files_root(directory) / item["stored"]).resolve()
            if path.is_relative_to(root):
                referenced.add(path)
    if not map_root.is_dir():
        return
    for path in sorted(map_root.rglob("*"), reverse=True):
        resolved = path.resolve()
        if path.is_file() and resolved not in referenced:
            path.unlink()
        elif path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass


def remove_map_files(map_id: str, directory: Path) -> None:
    check_id(map_id, "map id")
    root = files_root(directory).resolve()
    target = (root / map_id).resolve()
    if target.is_relative_to(root) and target.is_dir():
        for path in sorted(target.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        target.rmdir()


def fresh_file_id(node: dict, extra: set[str] | None = None) -> str:
    existing = {item["id"] for item in node.get("files", [])}
    if extra:
        existing.update(extra)
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    for _ in range(30):
        file_id = "f" + "".join(secrets.choice(alphabet) for _ in range(6))
        if file_id not in existing:
            return file_id
    raise MapError("could not mint a file id")


def _disk_stems(folder: Path, map_id: str, node_id: str) -> set[str]:
    node_dir = files_root(folder) / map_id / node_id
    if not node_dir.is_dir():
        return set()
    return {path.stem for path in node_dir.iterdir() if path.is_file()}


def store_blob(map_id: str, node_id: str, name: str, data: bytes, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    doc = load_map(map_id, folder)
    node = _require(doc, node_id)
    stems = _disk_stems(folder, map_id, node_id)
    if max(len(node["files"]), len(stems)) >= MAX_FILES:
        raise MapError("too many files on this node")
    if not isinstance(data, bytes) or len(data) > MAX_FILE_BYTES:
        raise MapError("file too large")
    shown = display_name(name)
    file_id = fresh_file_id(node, stems)
    stored = f"{map_id}/{node_id}/{file_id}{file_suffix(shown)}"
    dest = (files_root(folder) / stored).resolve()
    root = files_root(folder).resolve()
    if not dest.is_relative_to(root):
        raise MapError("bad file path")
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".lewdmind-file-", dir=dest.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, dest)
        os.chmod(dest, 0o600)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return {"id": file_id, "name": shown, "stored": stored, "bytes": len(data)}


def attach_file(map_id: str, node_id: str, name: str, data: bytes, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    record = store_blob(map_id, node_id, name, data, folder)
    doc = load_map(map_id, folder)
    _require(doc, node_id)["files"].append(record)
    return save_map(doc, folder)


def detach_file(map_id: str, node_id: str, file_id: str, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    doc = load_map(map_id, folder)
    node = _require(doc, node_id)
    check_id(file_id, "file id")
    if not any(item["id"] == file_id for item in node["files"]):
        raise MapError(f"unknown file {file_id}")
    node["files"] = [item for item in node["files"] if item["id"] != file_id]
    return save_map(doc, folder)


class Missing(FileNotFoundError):
    """A file the caller asked for is not on disk."""


def find_blob(map_id: str, node_id: str, file_id: str, directory: Path | None = None) -> Path:
    folder = directory or maps_dir()
    check_id(map_id, "map id")
    check_id(node_id, "node id")
    check_id(file_id, "file id")
    root = files_root(folder).resolve()
    node_dir = (root / map_id / node_id).resolve()
    if not node_dir.is_relative_to(root) or not node_dir.is_dir():
        raise Missing("file not found")
    hits = [path for path in node_dir.iterdir() if path.is_file() and path.stem == file_id]
    if len(hits) != 1:
        raise Missing("file not found")
    found = hits[0].resolve()
    if not found.is_relative_to(node_dir):
        raise Missing("file not found")
    return found


def _empty_catalog() -> dict:
    return {"schema": SCHEMA_LIBRARY, "updated": now_iso(), "folders": [], "placement": {}}


def validate_catalog(doc: object) -> dict:
    if not isinstance(doc, dict):
        raise MapError("library must be an object")
    if set(doc) != {"schema", "updated", "folders", "placement"}:
        raise MapError("library fields must be schema, updated, folders, and placement")
    if doc["schema"] != SCHEMA_LIBRARY:
        raise MapError(f"library schema must be {SCHEMA_LIBRARY}")
    updated = doc["updated"]
    if not isinstance(updated, str) or not updated.strip() or len(updated) > 40:
        raise MapError("updated must be a short timestamp string")
    raw_folders = doc["folders"]
    if not isinstance(raw_folders, list) or len(raw_folders) > 100:
        raise MapError("folders must be a list of at most 100")
    folders = []
    seen: set[str] = set()
    for item in raw_folders:
        if not isinstance(item, dict) or not {"id", "name"} <= set(item) or set(item) - {"id", "name", "parent"}:
            raise MapError("folder must contain id and name")
        folder_id = check_id(item["id"], "folder id")
        if folder_id in seen:
            raise MapError("folder ids must be unique")
        seen.add(folder_id)
        parent = item.get("parent", None)
        if parent is not None:
            parent = check_id(parent, "parent")
        folders.append({
            "id": folder_id,
            "name": _clean_line(item["name"], "folder name", MAX_FOLDER, allow_empty=False),
            "parent": parent,
        })
    _reject_folder_cycles(folders)
    raw_placement = doc["placement"]
    if not isinstance(raw_placement, dict):
        raise MapError("placement must be an object")
    placement = {}
    for map_id, folder_id in raw_placement.items():
        placement[check_id(map_id, "map id")] = check_id(folder_id, "folder id")
        if placement[map_id] not in seen:
            raise MapError(f"placement {map_id} points at missing folder {folder_id}")
    return {
        "schema": SCHEMA_LIBRARY,
        "updated": updated.strip(),
        "folders": folders,
        "placement": placement,
    }


def _reject_folder_cycles(folders: list[dict]) -> None:
    by_id = {item["id"]: item for item in folders}
    for item in folders:
        parent = item["parent"]
        if parent is not None and parent not in by_id:
            raise MapError(f"folder {item['id']} points at missing parent {parent}")
        seen: set[str] = set()
        cursor: str | None = item["id"]
        while cursor is not None:
            if cursor in seen:
                raise MapError(f"cycle at folder {item['id']}")
            seen.add(cursor)
            cursor = by_id[cursor]["parent"]


def _folder_tree(folders: list[dict], folder_id: str) -> set[str]:
    children: dict[str | None, list[str]] = {}
    for item in folders:
        children.setdefault(item["parent"], []).append(item["id"])
    gone: set[str] = set()
    stack = [folder_id]
    while stack:
        current = stack.pop()
        if current in gone:
            continue
        gone.add(current)
        stack.extend(children.get(current, []))
    return gone


def load_catalog(directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    path = folder / LIBRARY_NAME
    if not path.is_file():
        return _empty_catalog()
    return validate_catalog(json.loads(path.read_text(encoding="utf-8")))


def save_catalog(catalog: dict, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    folder.mkdir(parents=True, exist_ok=True)
    clean = validate_catalog(catalog)
    clean["updated"] = now_iso()
    path = folder / LIBRARY_NAME
    payload = json.dumps(clean, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".lewdmind-library-", suffix=".json", dir=folder)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return clean


def library_view(directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    catalog = load_catalog(folder)
    rows = []
    for row in list_maps(folder):
        item = dict(row)
        item["folder"] = catalog["placement"].get(row["id"])
        rows.append(item)
    return {"folders": catalog["folders"], "maps": rows}


def add_folder(folder_id: str, name: str, directory: Path | None = None, parent: str | None = None) -> dict:
    folder = directory or maps_dir()
    catalog = load_catalog(folder)
    folder_id = check_id(folder_id, "folder id")
    if any(item["id"] == folder_id for item in catalog["folders"]):
        raise MapError("folder already exists")
    if parent is not None:
        parent = check_id(parent, "parent")
    catalog["folders"].append({"id": folder_id, "name": name, "parent": parent})
    return save_catalog(catalog, folder)


def rename_folder(folder_id: str, name: str, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    catalog = load_catalog(folder)
    match = next((item for item in catalog["folders"] if item["id"] == folder_id), None)
    if match is None:
        raise MapError(f"unknown folder {folder_id}")
    match["name"] = name
    return save_catalog(catalog, folder)


def set_folder_parent(folder_id: str, parent: str | None, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    catalog = load_catalog(folder)
    folder_id = check_id(folder_id, "folder id")
    match = next((item for item in catalog["folders"] if item["id"] == folder_id), None)
    if match is None:
        raise MapError(f"unknown folder {folder_id}")
    if parent is not None:
        parent = check_id(parent, "parent")
    match["parent"] = parent
    return save_catalog(catalog, folder)


def delete_folder(folder_id: str, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    catalog = load_catalog(folder)
    folder_id = check_id(folder_id, "folder id")
    if not any(item["id"] == folder_id for item in catalog["folders"]):
        raise MapError(f"unknown folder {folder_id}")
    gone = _folder_tree(catalog["folders"], folder_id)
    catalog["folders"] = [item for item in catalog["folders"] if item["id"] not in gone]
    catalog["placement"] = {
        map_id: placed for map_id, placed in catalog["placement"].items() if placed not in gone
    }
    return save_catalog(catalog, folder)


def place_map(map_id: str, folder_id: str | None, directory: Path | None = None) -> dict:
    folder = directory or maps_dir()
    load_map(map_id, folder)
    catalog = load_catalog(folder)
    if folder_id is None:
        catalog["placement"].pop(map_id, None)
    else:
        check_id(folder_id, "folder id")
        if not any(item["id"] == folder_id for item in catalog["folders"]):
            raise MapError(f"unknown folder {folder_id}")
        catalog["placement"][map_id] = folder_id
    return save_catalog(catalog, folder)


def seed_if_empty(directory: Path | None = None) -> dict | None:
    folder = directory or maps_dir()
    folder.mkdir(parents=True, exist_ok=True)
    readme = folder / "README.md"
    if not readme.exists():
        readme.write_text(MAPS_README, encoding="utf-8")
    has_map = any(path.suffix == ".json" and ID_RE.fullmatch(path.stem) for path in folder.iterdir())
    if has_map:
        return None
    example = json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))
    return save_map(example, folder)
