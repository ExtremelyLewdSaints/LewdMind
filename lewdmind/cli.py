"""Bot-facing CLI. Prints machine-readable lines and writes the same JSON as the UI."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from lewdmind.model import (
    Conflict,
    MapError,
    add_folder,
    add_node,
    attach_file,
    create_map,
    delete_folder,
    delete_map,
    delete_node,
    detach_file,
    library_view,
    list_maps,
    load_map,
    map_revision,
    maps_dir,
    move_node,
    place_map,
    rename_folder,
    save_map,
    seed_if_empty,
    set_color,
    set_parent,
    set_text,
)
from lewdmind.server import serve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="lewdmind", description="Edit LewdMind JSON maps.")
    parser.add_argument("--maps", help="Map directory. Defaults to LEWDMIND_MAPS or the vault MindMaps folder.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="Print id, title, and updated time")
    sub.add_parser("seed", help="Write legion.json when the folder has no maps")
    show = sub.add_parser("show", help="Print one map as JSON")
    show.add_argument("map_id")
    validate_cmd = sub.add_parser("validate", help="Load a map and report ok")
    validate_cmd.add_argument("map_id")

    create = sub.add_parser("create", help="Create a one-node map")
    create.add_argument("map_id")
    create.add_argument("--title", required=True)

    remove = sub.add_parser("delete-map")
    remove.add_argument("map_id")

    add = sub.add_parser("add-node", help="Print the new node id")
    add.add_argument("map_id")
    add.add_argument("--text", required=True)
    add.add_argument("--parent", default=None)
    add.add_argument("--color", default="vesper")
    add.add_argument("--x", type=float, default=None)
    add.add_argument("--y", type=float, default=None)
    add.add_argument("--id", dest="node_id", default=None)

    text = sub.add_parser("set-text")
    text.add_argument("map_id")
    text.add_argument("node_id")
    text.add_argument("text")

    color = sub.add_parser("set-color")
    color.add_argument("map_id")
    color.add_argument("node_id")
    color.add_argument("color")

    parent = sub.add_parser("set-parent")
    parent.add_argument("map_id")
    parent.add_argument("node_id")
    parent.add_argument("--parent", default=None)
    parent.add_argument("--clear", action="store_true")

    move = sub.add_parser("move")
    move.add_argument("map_id")
    move.add_argument("node_id")
    move.add_argument("--x", type=float, required=True)
    move.add_argument("--y", type=float, required=True)

    drop = sub.add_parser("delete-node", help="Reparent children onto the deleted node's parent")
    drop.add_argument("map_id")
    drop.add_argument("node_id")

    attach = sub.add_parser("attach", help="Copy a file onto a node and print the file id")
    attach.add_argument("map_id")
    attach.add_argument("node_id")
    attach.add_argument("file")

    detach = sub.add_parser("detach-file")
    detach.add_argument("map_id")
    detach.add_argument("node_id")
    detach.add_argument("file_id")

    sub.add_parser("folders")
    folder_add = sub.add_parser("folder-add")
    folder_add.add_argument("folder_id")
    folder_add.add_argument("--name", required=True)
    folder_add.add_argument("--parent", default=None, help="Put this folder inside another folder")
    folder_rename = sub.add_parser("folder-rename")
    folder_rename.add_argument("folder_id")
    folder_rename.add_argument("--name", required=True)
    folder_delete = sub.add_parser("folder-delete")
    folder_delete.add_argument("folder_id")
    place = sub.add_parser("place")
    place.add_argument("map_id")
    place.add_argument("--folder", default=None)
    place.add_argument("--clear", action="store_true")

    server = sub.add_parser("serve", help="Start the local UI")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=7423)

    args = parser.parse_args(argv)
    if args.maps:
        os.environ["LEWDMIND_MAPS"] = args.maps
    try:
        return _run(args)
    except (MapError, Conflict, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace) -> int:
    cmd = args.cmd
    if cmd == "serve":
        serve(args.host, args.port)
        return 0
    if cmd == "list":
        for row in list_maps():
            print(f"{row['id']}\t{row['title']}\t{row.get('updated', '')}")
        return 0
    if cmd == "seed":
        doc = seed_if_empty()
        print(doc["id"] if doc else "unchanged")
        return 0
    if cmd == "show":
        print(json.dumps(load_map(args.map_id), indent=2, ensure_ascii=False))
        return 0
    if cmd == "validate":
        load_map(args.map_id)
        print("ok")
        return 0
    if cmd == "create":
        doc = create_map(args.map_id, args.title)
        print(maps_dir() / f"{doc['id']}.json")
        return 0
    if cmd == "delete-map":
        delete_map(args.map_id)
        print(args.map_id)
        return 0
    if cmd == "add-node":
        doc = load_map(args.map_id)
        base = map_revision(args.map_id)
        parent = args.parent or None
        doc = add_node(
            doc,
            text=args.text,
            parent=parent,
            color=args.color,
            x=args.x,
            y=args.y,
            node_id=args.node_id,
        )
        save_map(doc, base=base)
        print(doc["nodes"][-1]["id"])
        return 0
    if cmd == "set-text":
        return _edit(args.map_id, lambda doc: set_text(doc, args.node_id, args.text))
    if cmd == "set-color":
        return _edit(args.map_id, lambda doc: set_color(doc, args.node_id, args.color))
    if cmd == "set-parent":
        if args.clear:
            parent = None
        elif args.parent:
            parent = args.parent
        else:
            raise MapError("pass --parent ID or --clear")
        return _edit(args.map_id, lambda doc: set_parent(doc, args.node_id, parent))
    if cmd == "move":
        return _edit(args.map_id, lambda doc: move_node(doc, args.node_id, args.x, args.y))
    if cmd == "delete-node":
        return _edit(args.map_id, lambda doc: delete_node(doc, args.node_id))
    if cmd == "attach":
        payload = Path(args.file).expanduser().read_bytes()
        doc = attach_file(args.map_id, args.node_id, Path(args.file).name, payload)
        node = next(item for item in doc["nodes"] if item["id"] == args.node_id)
        print(node["files"][-1]["id"])
        return 0
    if cmd == "detach-file":
        detach_file(args.map_id, args.node_id, args.file_id)
        print(args.file_id)
        return 0
    if cmd == "folders":
        view = library_view()
        for item in view["folders"]:
            print(f"{item['id']}\t{item['name']}\t{item.get('parent') or ''}")
        return 0
    if cmd == "folder-add":
        add_folder(args.folder_id, args.name, parent=args.parent or None)
        print(args.folder_id)
        return 0
    if cmd == "folder-rename":
        rename_folder(args.folder_id, args.name)
        print(args.folder_id)
        return 0
    if cmd == "folder-delete":
        delete_folder(args.folder_id)
        print(args.folder_id)
        return 0
    if cmd == "place":
        if args.clear:
            folder_id = None
        elif args.folder:
            folder_id = args.folder
        else:
            raise MapError("pass --folder ID or --clear")
        place_map(args.map_id, folder_id)
        print(args.map_id)
        return 0
    raise MapError(f"unknown command {cmd}")


def _edit(map_id: str, mutate) -> int:
    doc = load_map(map_id)
    base = map_revision(map_id)
    save_map(mutate(doc), base=base)
    print(map_id)
    return 0
