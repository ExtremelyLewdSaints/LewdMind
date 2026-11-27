# LewdMind

![Library. Maps sit in folders. Shelves is inside Legion, and two maps stay Unfiled.](docs/screenshots/01-library.png)

![Map. A line joins each node to the one under it.](docs/screenshots/01-map.png)

A local mind map with Legion colors. One Python process, no packages, loopback only.

Desktop first. The page, buttons, and this file are English. Node text may be any language.

## Paths

| What | Path |
|------|------|
| App | `~/projects/lewdmind/` |
| Maps | `~/obsidian-vault/VioraTask/MindMaps/{id}.json` |
| Schema | `schema/lewdmind-2.schema.json` (version 1 still opens) |
| Library | `MindMaps/_library.json` (`schema/lewdmind-library-1.schema.json`) |
| File bytes | `MindMaps/files/{map}/{node}/` |
| Example | `examples/legion.json` |

Override the map folder with `LEWDMIND_MAPS` or `--maps`. New map files are mode `0600`.

## Start

```bash
cd ~/projects/lewdmind
./start.sh
```

Open [http://127.0.0.1:7423/](http://127.0.0.1:7423/). That page is the library. A map opens at `/m/{id}`. `?map=legion` still jumps straight to that map.

Nasty Command Pit has a **LewdMind** row in the Vesper list. Run starts `./start.sh` and opens that page. With no arguments the script only runs `python3 -m lewdmind serve --port 7423`. It does not look for an existing process and it does not stop one. If port 7423 is already taken, the new start fails and the process that already has the port keeps it. Stop that process, then run `./start.sh` again. The page is read from disk, so a refresh is enough for HTML and script changes. A Python change loads only when a new process starts.

The first start writes `legion.json` when the folder has no maps, plus a short `README.md` beside the files.

Stop the server with Ctrl+C. `./start.sh serve --port 7430` uses another port. The process refuses any host other than loopback.

## Conflicts and logs

A save does not overwrite a map that changed after it was loaded. The page sends the revision from that load. If the file differs, the server returns `409` and `map changed on disk; reload before saving`. The open tab keeps its edits. **Reload** reads the file again and drops those edits. A client that omits the revision is checked against the `updated` timestamp instead. The CLI takes the revision between load and save.

Request lines still go to stdout. The same lines are appended to `lewdmind.log` in the maps directory (`~/obsidian-vault/VioraTask/MindMaps/lewdmind.log`, or `LEWDMIND_MAPS`). At 1 MB the file is truncated, then the new line is written.

## Library

`/` lists every map. **New folder** adds a top shelf. **New folder** on a shelf adds a folder inside it. The **Inside** menu moves a folder under another shelf, or back to the top. A folder cannot sit inside itself or inside one of its own folders. Each card can move a map into any folder or back to Unfiled. Deleting a folder also deletes the folders inside it. The map files stay and move to Unfiled.

Folders live in `_library.json`, not in the map files. The stem `_library` is not a map id.

## On the map

- Drag a node to move it. Every child and grandchild moves by the same amount, so the cluster keeps its shape. Drop it on another node to make that node the parent. A node cannot sit under itself or under one of its own children. Drag empty space to pan. Scroll to zoom. **+** and **−** zoom around the center. **Fit** frames every node.
- **Tidy** keeps the current arrangement and pushes apart nodes whose cards are closer than a small gap. It does not pull distant nodes together.
- **Add node** (N) adds a child of the selection, or a new root when nothing is selected.
- Double-click or Enter edits the label. Enter inside the label breaks the line. Click away or Ctrl+Enter keeps it. Escape puts the old text back. An `http://` or `https://` address in the label opens in a new tab. The file still stores that address as ordinary text. Delete asks first, on the button and on the Del key. It then removes the node and reparents its children onto the deleted node's parent. The last node stays.
- **Attach** (or drop a file on a node) stores up to 20 files, 25 MB each. The link is kept on the next **Save**. **Remove** drops it from the node; Save deletes the bytes.
- A count sits on a node that has files. The tray lists the selected node's files.
- Right-click a node for Add node, Delete, zoom, Fit, Attach, and Color.
- Colors open from the dock dot, without widening the bar. Keys 1–5 are still Lilith, Vesper, Vira, Nyx, and Viora. The palette also has Crimson, Gold, Amber, Ice, and Rose. Custom is a picker or `#rrggbb`. A color applies to the selected node.
- **Save** (Ctrl+S) writes the JSON file. **Reload** reads it again. Switching maps asks before dropping unsaved edits.
- **Library** returns to the shelf.

A saved viewport of `{ "x": 0, "y": 0, "zoom": 1 }` means "fit on open". After you pan and save, the next open restores that view.

## File shape (`lewdmind/2`)

Version 1 files still open. A save writes version 2 and adds `"files": []` on every node.

```json
{
  "schema": "lewdmind/2",
  "id": "legion",
  "title": "Lewd Saint Sisters",
  "updated": "2026-11-22T10:12:00+09:00",
  "viewport": { "x": 0, "y": 0, "zoom": 1 },
  "nodes": [
    {
      "id": "viora",
      "text": "Viora",
      "x": 0,
      "y": 0,
      "color": "viora",
      "parent": null,
      "files": [
        {
          "id": "fnote01",
          "name": "note.txt",
          "stored": "legion/viora/fnote01.txt",
          "bytes": 5
        }
      ]
    }
  ]
}
```

Rules a bot must keep:

- File name is `{id}.json`. `id` inside the file matches the stem.
- Ids match `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`.
- `parent` is `null` or another node id. The graph is a forest: no cycles, no missing parents.
- `color` is `lilith`, `vesper`, `vira`, `nyx`, `viora`, `crimson`, `gold`, `amber`, `ice`, `rose`, or `#rrggbb`. A save stores hex in lower case.
- `text` is at most 400 characters and 12 lines. A line break in the text stays. A long line also wraps in the card. `title` is 1–80 characters.
- `x` and `y` are between -20000 and 20000. `zoom` is between 0.2 and 4.
- `files` is 0..20 records: `id`, `name` (1..120), `stored`, `bytes` (0..25 MB).
- `stored` must be `{mapId}/{nodeId}/{fileId}` plus the safe suffix of `name` (`.` and 1..8 lower-case letters or digits, or nothing).
- Bytes live at `files/{stored}` next to the maps, mode `0600`. A save deletes bytes no node still lists.
- No extra keys. At least one node, at most 400.
- `updated` is a short timestamp. Prefer `YYYY-MM-DDTHH:MM:SS+09:00`. The server rewrites it on save.

`_library.json` is `lewdmind-library/1`: `folders` are `{id, name, parent}` (name 1..40). `parent` is another folder id, or `null` for a top shelf. An older file may omit `parent`; that folder stays at the top. `placement` maps a map id to a folder id. Omit a map to leave it unfiled.

The UI will not see a direct file edit until **Reload** (or a fresh page load). Saving the open page after that overwrites the file.

## CLI

Same documents as the UI. From `~/projects/lewdmind`:

```bash
./start.sh list
./start.sh show legion
./start.sh validate legion
./start.sh create night --title "Night notes"
./start.sh add-node legion --parent vesper --text "Night notes" --color nyx
./start.sh set-text legion mind "LewdMind v1"
./start.sh set-color legion mind lilith
./start.sh set-parent legion mind viora
./start.sh set-parent legion mind --clear
./start.sh move legion mind --x 40 --y 80
./start.sh delete-node legion mind
./start.sh attach legion viora ./note.txt
./start.sh detach-file legion viora fnote01
./start.sh folder-add night --name "Night notes"
./start.sh folder-add dreams --name "Dreams" --parent night
./start.sh place legion --folder night
./start.sh place legion --clear
./start.sh folder-rename night --name "Night"
./start.sh folder-delete night
./start.sh folders
./start.sh delete-map night
```

`add-node` prints the new node id. `attach` prints the new file id. `list` prints `id`, title, and `updated`, separated by tabs. `folders` prints `id`, name, and parent, separated by tabs. An empty parent is a top shelf. `folder-delete` removes that folder and every folder inside it. Map files stay and become unfiled.

`python3 -m lewdmind` is the same entry as `./start.sh`.

## Checks

```bash
cd ~/projects/lewdmind
python3 -m unittest discover -s tests -v
```

Python 3.10+ from the standard library. Nothing to install.

## Later

Not in v1: free edges that are not a parent link, long notes on a node, per-node size, export, more than one machine.

## License

MIT — see [LICENSE](LICENSE).

Copyright (c) 2026 ExtremelyLewdSaints with assistance from Grok (xAI).
