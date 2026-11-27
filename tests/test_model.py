"""Schema, forest edits, and the loopback API."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(ROOT))

from lewdmind.cli import main
from lewdmind.model import (
    EXAMPLE_PATH,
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
    load_catalog,
    load_map,
    map_revision,
    place_map,
    save_map,
    set_folder_parent,
    set_parent,
    set_text,
    validate,
)
from lewdmind.server import append_log, make_server

JAPANESE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


def sample(title="Demo"):
    return {
        "schema": "lewdmind/1",
        "id": "demo",
        "title": title,
        "updated": "2026-11-22T10:00:00+09:00",
        "viewport": {"x": 0, "y": 0, "zoom": 1},
        "nodes": [
            {"id": "root", "text": "Root", "x": 0, "y": 0, "color": "viora", "parent": None},
            {"id": "a", "text": "Child", "x": 200, "y": 40, "color": "vesper", "parent": "root"},
            {"id": "b", "text": "Leaf", "x": 400, "y": 80, "color": "nyx", "parent": "a"},
        ],
    }


class ModelTests(unittest.TestCase):
    def test_example_file_validates(self):
        doc = validate(json.loads(EXAMPLE_PATH.read_text(encoding="utf-8")))
        self.assertEqual(doc["id"], "legion")
        self.assertIn("viora", {node["id"] for node in doc["nodes"]})

    def test_rejects_cycle_unknown_field_and_bad_color(self):
        cycled = sample()
        cycled["nodes"][1]["parent"] = "b"
        cycled["nodes"][2]["parent"] = "a"
        with self.assertRaises(MapError):
            validate(cycled)
        extra = sample()
        extra["note"] = "nope"
        with self.assertRaises(MapError):
            validate(extra)
        bad = sample()
        bad["nodes"][0]["color"] = "sparkle"
        with self.assertRaises(MapError):
            validate(bad)

    def test_delete_reparents_children(self):
        doc = delete_node(sample(), "a")
        by_id = {node["id"]: node for node in doc["nodes"]}
        self.assertNotIn("a", by_id)
        self.assertEqual(by_id["b"]["parent"], "root")

    def test_cannot_parent_a_descendant(self):
        with self.assertRaises(MapError):
            set_parent(sample(), "root", "b")

    def test_roundtrip_and_id_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            doc = create_map("notes", "Night notes", folder)
            self.assertTrue((folder / "notes.json").is_file())
            doc = add_node(doc, text="A whisper", parent="root", color="lilith", node_id="w1")
            save_map(doc, folder)
            loaded = load_map("notes", folder)
            self.assertEqual(loaded["nodes"][-1]["text"], "A whisper")
            loaded["id"] = "other"
            (folder / "notes.json").write_text(json.dumps(loaded), encoding="utf-8")
            with self.assertRaises(MapError):
                load_map("notes", folder)

    def test_save_rejects_a_stale_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            doc = create_map("notes", "Night notes", folder)
            stale = json.loads(json.dumps(doc))
            path = folder / "notes.json"
            path.write_text(
                path.read_text(encoding="utf-8").replace(doc["updated"], "2000-01-01T00:00:00+09:00"),
                encoding="utf-8",
            )
            stale["title"] = "Lost"
            with self.assertRaises(Conflict):
                save_map(stale, folder)
            self.assertEqual(load_map("notes", folder)["title"], "Night notes")
            base = map_revision("notes", folder)
            edited = load_map("notes", folder)
            path.write_text(path.read_text(encoding="utf-8").replace("Night notes", "Hand"), encoding="utf-8")
            edited["title"] = "Lost again"
            with self.assertRaises(Conflict):
                save_map(edited, folder, base=base)
            self.assertIn("Hand", path.read_text(encoding="utf-8"))

    def test_text_keeps_manual_breaks(self):
        broken = sample()
        broken["nodes"][0]["text"] = "  one  \n two \n"
        clean = validate(broken)
        self.assertEqual(clean["nodes"][0]["text"], "one\ntwo")
        too_many = sample()
        too_many["nodes"][0]["text"] = "\n".join(["a"] * 13)
        with self.assertRaises(MapError):
            validate(too_many)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            doc = create_map("notes", "Night notes", folder)
            doc = set_text(doc, "root", "alpha\nbeta")
            save_map(doc, folder)
            self.assertEqual(load_map("notes", folder)["nodes"][0]["text"], "alpha\nbeta")

    def test_link_is_an_obsidian_uri(self):
        plain = sample()
        self.assertEqual(validate(plain)["nodes"][0]["link"], "")
        linked = sample()
        linked["nodes"][0]["link"] = "obsidian://open?vault=obsidian-vault&file=Note.md"
        self.assertEqual(
            validate(linked)["nodes"][0]["link"],
            "obsidian://open?vault=obsidian-vault&file=Note.md",
        )
        web = sample()
        web["nodes"][0]["link"] = "https://example.com"
        with self.assertRaises(MapError):
            validate(web)

    def test_preset_and_hex_colors(self):
        named = sample()
        named["nodes"][0]["color"] = "gold"
        self.assertEqual(validate(named)["nodes"][0]["color"], "gold")
        custom = sample()
        custom["nodes"][0]["color"] = "#A1B2C3"
        self.assertEqual(validate(custom)["nodes"][0]["color"], "#a1b2c3")
        short = sample()
        short["nodes"][0]["color"] = "#abc"
        with self.assertRaises(MapError):
            validate(short)

    def test_v1_upgrades_and_file_roundtrip(self):
        doc = validate(sample())
        self.assertEqual(doc["schema"], "lewdmind/2")
        self.assertEqual(doc["nodes"][0]["files"], [])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            save_map(sample(), folder)
            saved = attach_file("demo", "root", "note.txt", b"hello", folder)
            root = next(node for node in saved["nodes"] if node["id"] == "root")
            self.assertEqual(root["files"][0]["name"], "note.txt")
            self.assertEqual(root["files"][0]["bytes"], 5)
            blob = folder / "files" / root["files"][0]["stored"]
            self.assertEqual(blob.read_bytes(), b"hello")
            self.assertEqual(blob.stat().st_mode & 0o777, 0o600)
            cleared = detach_file("demo", "root", root["files"][0]["id"], folder)
            root = next(node for node in cleared["nodes"] if node["id"] == "root")
            self.assertEqual(root["files"], [])
            self.assertFalse(blob.exists())

    def test_folders_keep_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            create_map("demo", "Demo", folder)
            add_folder("night", "Night", folder)
            place_map("demo", "night", folder)
            self.assertEqual(library_view(folder)["maps"][0]["folder"], "night")
            delete_folder("night", folder)
            self.assertTrue((folder / "demo.json").is_file())
            self.assertIsNone(library_view(folder)["maps"][0]["folder"])
            delete_map("demo", folder)
            self.assertFalse((folder / "demo.json").exists())

    def test_nested_folders_delete_together_and_keep_maps(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            raw = {
                "schema": "lewdmind-library/1",
                "updated": "2026-11-22T10:00:00+09:00",
                "folders": [{"id": "plain", "name": "Plain"}],
                "placement": {},
            }
            (folder / "_library.json").write_text(json.dumps(raw), encoding="utf-8")
            self.assertIsNone(load_catalog(folder)["folders"][0]["parent"])
            create_map("rootmap", "Root map", folder)
            create_map("childmap", "Child map", folder)
            create_map("keep", "Keep", folder)
            add_folder("shelf", "Shelf", folder)
            add_folder("inner", "Inner", folder, parent="shelf")
            add_folder("other", "Other", folder)
            place_map("rootmap", "shelf", folder)
            place_map("childmap", "inner", folder)
            place_map("keep", "other", folder)
            with self.assertRaises(MapError):
                set_folder_parent("shelf", "inner", folder)
            with self.assertRaises(MapError):
                add_folder("lost", "Lost", folder, parent="missing")
            delete_folder("shelf", folder)
            view = library_view(folder)
            self.assertEqual({item["id"] for item in view["folders"]}, {"plain", "other"})
            placed = {row["id"]: row["folder"] for row in view["maps"]}
            self.assertIsNone(placed["rootmap"])
            self.assertIsNone(placed["childmap"])
            self.assertEqual(placed["keep"], "other")
            self.assertTrue((folder / "rootmap.json").is_file())
            self.assertTrue((folder / "childmap.json").is_file())

    def test_english_sources(self):
        for path in ROOT.rglob("*"):
            if path.suffix.lower() not in {".py", ".js", ".css", ".html", ".md", ".json", ".svg"}:
                continue
            if "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(JAPANESE.search(text), str(path))


class CliTests(unittest.TestCase):
    def test_cli_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main(["--maps", tmp, "create", "demo", "--title", "Demo"]), 0)
            self.assertEqual(
                main(["--maps", tmp, "add-node", "demo", "--text", "Nyx eye", "--parent", "root", "--color", "nyx", "--id", "eye"]),
                0,
            )
            self.assertEqual(main(["--maps", tmp, "set-text", "demo", "eye", "Nyx watch"]), 0)
            self.assertEqual(main(["--maps", tmp, "move", "demo", "eye", "--x", "12", "--y", "-4"]), 0)
            doc = load_map("demo", Path(tmp))
            eye = next(node for node in doc["nodes"] if node["id"] == "eye")
            self.assertEqual(eye["text"], "Nyx watch")
            self.assertEqual(eye["x"], 12)
            self.assertEqual(main(["--maps", tmp, "validate", "demo"]), 0)
            self.assertEqual(main(["--maps", tmp, "delete-node", "demo", "eye"]), 0)
            self.assertEqual(main(["--maps", tmp, "delete-map", "demo"]), 0)
            self.assertFalse((Path(tmp) / "demo.json").exists())


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["LEWDMIND_MAPS"] = self.tmp.name
        self.httpd = make_server("127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()
        os.environ.pop("LEWDMIND_MAPS", None)

    def request(self, method, path, payload=None, headers=None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        hdrs = {"Content-Type": "application/json"}
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method=method,
            headers=hdrs,
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                body = response.read().decode("utf-8")
                return response.status, json.loads(body) if body[:1] in "{[" else body
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read().decode("utf-8")
                return exc.code, json.loads(raw)
            finally:
                exc.close()

    def test_page_and_map_flow(self):
        page = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=5)
        html = page.read().decode("utf-8")
        self.assertIn("LewdMind", html)
        self.assertEqual(page.headers["X-Content-Type-Options"], "nosniff")
        status, _ = self.request("GET", "/static/../server.py")
        self.assertEqual(status, 404)
        code, created = self.request("POST", "/api/maps", {"id": "demo", "title": "Demo"})
        self.assertEqual(code, 201)
        self.assertEqual(created["id"], "demo")
        created["nodes"].append(
            {"id": "n1", "text": "Child", "x": 10, "y": 20, "color": "vira", "parent": "root"}
        )
        code, saved = self.request("PUT", "/api/maps/demo", created)
        self.assertEqual(code, 200)
        self.assertEqual(saved["nodes"][1]["color"], "vira")
        bad = json.loads(json.dumps(saved))
        bad["nodes"][0]["parent"] = "n1"
        bad["nodes"][1]["parent"] = "root"
        code, error = self.request("PUT", "/api/maps/demo", bad)
        self.assertEqual(code, 400)
        self.assertIn("cycle", error["error"])
        code, _ = self.request("DELETE", "/api/maps/demo")
        self.assertEqual(code, 200)
        code, missing = self.request("GET", "/api/maps/demo")
        self.assertEqual(code, 404)
        self.assertEqual(missing["error"], "map not found")

    def test_library_and_upload(self):
        page = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/m/demo", timeout=5)
        html = page.read().decode("utf-8")
        self.assertIn('id="library"', html)
        self.assertIn('id="zoom-in"', html)
        self.assertIn('id="zoom-out"', html)
        code, created = self.request("POST", "/api/maps", {"id": "demo", "title": "Demo"})
        self.assertEqual(code, 201)
        code, catalog = self.request("POST", "/api/folders", {"id": "night", "name": "Night"})
        self.assertEqual(code, 201)
        self.assertEqual(catalog["folders"][0]["name"], "Night")
        code, placed = self.request("PUT", "/api/maps/demo/folder", {"folder": "night"})
        self.assertEqual(code, 200)
        code, library = self.request("GET", "/api/library")
        self.assertEqual(library["maps"][0]["folder"], "night")
        node_id = created["nodes"][0]["id"]
        payload = b"kept"
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/maps/demo/nodes/{node_id}/files",
            data=payload,
            method="POST",
            headers={"X-File-Name": "note.txt"},
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            record = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 201)
        created["nodes"][0]["files"] = [record]
        code, saved = self.request("PUT", "/api/maps/demo", created)
        self.assertEqual(code, 200)
        self.assertEqual(saved["schema"], "lewdmind/2")
        file_id = saved["nodes"][0]["files"][0]["id"]
        fetched = urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/api/maps/demo/nodes/{node_id}/files/{file_id}",
            timeout=5,
        )
        self.assertEqual(fetched.read(), payload)
        self.assertIn("note.txt", fetched.headers["Content-Disposition"])
        code, _ = self.request("DELETE", f"/api/maps/demo/nodes/{node_id}/files/{file_id}")
        self.assertEqual(code, 200)
        code, again = self.request("GET", "/api/maps/demo")
        self.assertEqual(again["nodes"][0]["files"], [])

    def test_conflict_returns_409_and_log_is_written(self):
        code, _ = self.request("POST", "/api/maps", {"id": "demo", "title": "Demo"})
        self.assertEqual(code, 201)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/maps/demo", timeout=5) as response:
            loaded = json.loads(response.read().decode("utf-8"))
            revision = response.headers["X-LewdMind-Revision"]
        self.assertEqual(len(revision), 64)
        path = Path(self.tmp.name) / "demo.json"
        path.write_text(path.read_text(encoding="utf-8").replace("Demo", "Other"), encoding="utf-8")
        code, error = self.request(
            "PUT",
            "/api/maps/demo",
            loaded,
            {"X-LewdMind-Base": revision},
        )
        self.assertEqual(code, 409)
        self.assertIn("reload", error["error"])
        self.assertIn("Other", path.read_text(encoding="utf-8"))
        log = Path(self.tmp.name) / "lewdmind.log"
        self.assertIn("[lewdmind]", log.read_text(encoding="utf-8"))
        folder = Path(self.tmp.name) / "logcheck"
        folder.mkdir()
        (folder / "lewdmind.log").write_text("x" * 50, encoding="utf-8")
        append_log("kept", folder, limit=40)
        self.assertEqual((folder / "lewdmind.log").read_text(encoding="utf-8"), "kept\n")


if __name__ == "__main__":
    unittest.main()
