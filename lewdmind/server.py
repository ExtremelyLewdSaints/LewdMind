"""Loopback HTTP server for LewdMind. No third-party packages."""

from __future__ import annotations

import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from lewdmind.model import (
    MAX_BYTES,
    MAX_FILE_BYTES,
    SCHEMA,
    Conflict,
    MapError,
    Missing,
    add_folder,
    create_map,
    delete_folder,
    delete_map,
    detach_file,
    find_blob,
    library_view,
    load_map,
    map_revision,
    maps_dir,
    place_map,
    rename_folder,
    save_map,
    seed_if_empty,
    set_folder_parent,
    store_blob,
    validate,
)

LOG_NAME = "lewdmind.log"
LOG_MAX_BYTES = 1_000_000

STATIC = Path(__file__).resolve().parent.parent / "static"
_ID = r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}"
MAP_PATH = re.compile(rf"^/api/maps/({_ID})$")
MAP_FILE = re.compile(rf"^/api/maps/({_ID})/nodes/({_ID})/files/({_ID})$")
MAP_FILES = re.compile(rf"^/api/maps/({_ID})/nodes/({_ID})/files$")
MAP_FOLDER = re.compile(rf"^/api/maps/({_ID})/folder$")
FOLDER_PATH = re.compile(rf"^/api/folders/({_ID})$")
PAGE_PATH = re.compile(rf"^/m/{_ID}$")
STATIC_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
INLINE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".txt", ".md"}


def _shown_name(map_id: str, node_id: str, file_id: str, fallback: str) -> str:
    try:
        doc = load_map(map_id)
    except (OSError, MapError, json.JSONDecodeError):
        return fallback
    for node in doc["nodes"]:
        if node["id"] != node_id:
            continue
        for item in node["files"]:
            if item["id"] == file_id:
                return item["name"]
    return fallback
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}


def append_log(line: str, folder: Path | None = None, limit: int = LOG_MAX_BYTES) -> None:
    try:
        directory = folder or maps_dir()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / LOG_NAME
        if path.is_file() and path.stat().st_size >= limit:
            path.write_text("", encoding="utf-8")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line.rstrip("\n") + "\n")
    except OSError:
        return


def emit(line: str) -> None:
    print(line, flush=True)
    append_log(line)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "LewdMind/1.0"

    def log_message(self, fmt: str, *args) -> None:
        emit(f"[lewdmind] {self.address_string()} {fmt % args}")

    def do_GET(self) -> None:
        self._guard(self._get)

    def do_POST(self) -> None:
        self._guard(self._post)

    def do_PUT(self) -> None:
        self._guard(self._put)

    def do_DELETE(self) -> None:
        self._guard(self._delete)

    def _get(self) -> None:
        path = urlparse(self.path).path
        if path == "/" or PAGE_PATH.fullmatch(path):
            self._file(STATIC / "index.html", TYPES[".html"])
            return
        if path.startswith("/static/"):
            self._static(path[len("/static/") :])
            return
        if path == "/api/library":
            self._json(200, library_view())
            return
        if path == "/api/maps":
            self._json(200, {"maps": library_view()["maps"]})
            return
        file_match = MAP_FILE.fullmatch(path)
        if file_match:
            self._send_blob(*file_match.groups())
            return
        match = MAP_PATH.fullmatch(path)
        if match:
            map_id = match.group(1)
            self._json(200, load_map(map_id), self._revision(map_id))
            return
        self._json(404, {"error": "not found"})

    def _post(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/maps":
            body = self._read_json()
            if not isinstance(body, dict):
                raise MapError("body must be an object")
            doc = create_map(str(body.get("id", "")), str(body.get("title", "")))
            folder_id = body.get("folder")
            if folder_id:
                place_map(doc["id"], str(folder_id))
            self._json(201, doc, self._revision(doc["id"]))
            return
        if path == "/api/folders":
            body = self._read_json()
            if not isinstance(body, dict):
                raise MapError("body must be an object")
            parent = body.get("parent")
            if parent in (None, ""):
                parent = None
            elif not isinstance(parent, str):
                raise MapError("parent must be a folder id")
            catalog = add_folder(str(body.get("id", "")), str(body.get("name", "")), parent=parent)
            self._json(201, catalog)
            return
        file_match = MAP_FILES.fullmatch(path)
        if file_match:
            self._post_file(*file_match.groups())
            return
        self._json(404, {"error": "not found"})

    def _put(self) -> None:
        path = urlparse(self.path).path
        folder_match = FOLDER_PATH.fullmatch(path)
        if folder_match:
            body = self._read_json()
            if not isinstance(body, dict):
                raise MapError("body must be an object")
            folder_id = folder_match.group(1)
            catalog = None
            if "parent" in body:
                parent = body.get("parent")
                if parent in (None, ""):
                    parent = None
                elif not isinstance(parent, str):
                    raise MapError("parent must be a folder id")
                catalog = set_folder_parent(folder_id, parent)
            if "name" in body:
                catalog = rename_folder(folder_id, str(body.get("name", "")))
            if catalog is None:
                raise MapError("folder update needs a name or a parent")
            self._json(200, catalog)
            return
        place_match = MAP_FOLDER.fullmatch(path)
        if place_match:
            body = self._read_json()
            if not isinstance(body, dict):
                raise MapError("body must be an object")
            folder_id = body.get("folder")
            catalog = place_map(place_match.group(1), None if folder_id in (None, "") else str(folder_id))
            self._json(200, catalog)
            return
        match = MAP_PATH.fullmatch(path)
        if not match:
            self._json(404, {"error": "not found"})
            return
        map_id = match.group(1)
        body = self._read_json()
        if not isinstance(body, dict):
            raise MapError("body must be an object")
        if body.get("id") not in (None, map_id):
            raise MapError("id does not match url")
        body["id"] = map_id
        body["schema"] = SCHEMA
        load_map(map_id)
        clean = validate(body)
        raw_base = self.headers.get("X-LewdMind-Base")
        base = raw_base.strip() if isinstance(raw_base, str) and raw_base.strip() else None
        saved = save_map(clean, base=base)
        self._json(200, saved, self._revision(map_id))

    def _delete(self) -> None:
        path = urlparse(self.path).path
        folder_match = FOLDER_PATH.fullmatch(path)
        if folder_match:
            catalog = delete_folder(folder_match.group(1))
            self._json(200, catalog)
            return
        file_match = MAP_FILE.fullmatch(path)
        if file_match:
            detach_file(*file_match.groups())
            self._json(200, {"ok": True, "id": file_match.group(3)})
            return
        match = MAP_PATH.fullmatch(path)
        if not match:
            self._json(404, {"error": "not found"})
            return
        delete_map(match.group(1))
        self._json(200, {"ok": True, "id": match.group(1)})

    def _post_file(self, map_id: str, node_id: str) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length < 0 or length > MAX_FILE_BYTES:
            raise MapError("file too large")
        raw_name = unquote(self.headers.get("X-File-Name", ""))
        data = self.rfile.read(length) if length else b""
        record = store_blob(map_id, node_id, raw_name, data)
        self._json(201, record)

    def _send_blob(self, map_id: str, node_id: str, file_id: str) -> None:
        path = find_blob(map_id, node_id, file_id)
        guessed = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        inline = path.suffix.lower() in INLINE_SUFFIXES
        content_type = guessed if inline else "application/octet-stream"
        disposition = "inline" if path.suffix.lower() in INLINE_SUFFIXES else "attachment"
        safe = quote(_shown_name(map_id, node_id, file_id, path.name))
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{safe}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _static(self, name: str) -> None:
        if not STATIC_NAME.fullmatch(name):
            self._json(404, {"error": "not found"})
            return
        path = (STATIC / name).resolve()
        if path.parent != STATIC.resolve() or not path.is_file():
            self._json(404, {"error": "not found"})
            return
        content_type = TYPES.get(path.suffix.lower())
        if content_type is None:
            self._json(404, {"error": "not found"})
            return
        self._file(path, content_type)

    def _file(self, path: Path, content_type: str) -> None:
        data = path.read_bytes()
        self._bytes(200, data, content_type)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length < 0 or length > MAX_BYTES:
            raise MapError("body too large")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            raise MapError("empty body")
        return json.loads(raw.decode("utf-8"))

    def _guard(self, fn) -> None:
        try:
            fn()
        except Missing as exc:
            self._json(404, {"error": str(exc)})
        except FileNotFoundError:
            self._json(404, {"error": "map not found"})
        except Conflict as exc:
            self._json(409, {"error": str(exc)})
        except MapError as exc:
            self._json(400, {"error": str(exc)})
        except json.JSONDecodeError:
            self._json(400, {"error": "invalid json"})
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"error": "bad request"})

    def _revision(self, map_id: str) -> dict[str, str]:
        return {"X-LewdMind-Revision": map_revision(map_id)}

    def _json(self, code: int, payload: dict, extra: dict[str, str] | None = None) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._bytes(code, data, "application/json; charset=utf-8", extra)

    def _bytes(self, code: int, data: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)


def make_server(host: str = "127.0.0.1", port: int = 7423) -> ThreadingHTTPServer:
    if host not in {"127.0.0.1", "localhost"}:
        raise MapError("LewdMind binds to loopback only")
    bind_host = "127.0.0.1"
    try:
        return ThreadingHTTPServer((bind_host, port), Handler)
    except OSError as exc:
        raise MapError(f"could not bind {bind_host}:{port}: {exc}") from exc


def serve(host: str = "127.0.0.1", port: int = 7423) -> None:
    seed_if_empty()
    httpd = make_server(host, port)
    bound = httpd.server_address[1]
    emit(f"LewdMind  http://127.0.0.1:{bound}/")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nLewdMind stopped", flush=True)
        append_log("LewdMind stopped")
    finally:
        httpd.server_close()
