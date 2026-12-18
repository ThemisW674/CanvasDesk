"""Sync the offline handbook and browser AI notes from the public block inventory."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.ai_gateway import BLOCK_CATALOG, development_guide


def catalog_outputs():
    catalog = json.loads(BLOCK_CATALOG.read_text(encoding="utf-8"))
    blocks, examples = catalog["blocks"], catalog["examples"]
    abilities, states = set(catalog["abilities"]), set(catalog["states"])
    builder = ROOT / "prototypes/canvasdesk-builder-v1.html"
    source = builder.read_text(encoding="utf-8")
    if len(blocks) != 12 or len({b["group"] for b in blocks.values()}) != 7:
        raise ValueError("Expected seven categories and twelve basic block roles")
    if abilities != {"join", "embed", "connect", "extend", "pack"}:
        raise ValueError("Missing combination capability")
    files = {symbol: ROOT / path for path, names in catalog["extensionSymbols"].items() for symbol in names}
    for key, b in blocks.items():
        if set(b["abilities"]) != abilities or not all(b.get(k) for k in ("entry", "input", "output", "runtime", "symbols")):
            raise ValueError(f"Incomplete catalog entry: {key}")
        for flag, note in b["abilities"].values():
            if flag not in states or not note.strip():
                raise ValueError(f"Missing status or description: {key}")
        for symbol in b["symbols"]:
            module = files.get(symbol)
            if module and not module.exists() and not module.parent.exists():
                continue  # This source is not part of a core-only export.
            code = module.read_text(encoding="utf-8") if module else source
            if not re.search(r"\b(?:function|const) " + re.escape(symbol) + r"\b", code):
                raise ValueError(f"Stale builder symbol: {symbol}")
    for key, e in examples.items():
        if (e["status"] not in states or not set(e["blocks"]) <= blocks.keys()
                or not set(e["abilities"]) <= abilities
                or not all(e.get(k) for k in ("title", "blocks", "abilities", "recipe", "steps", "check", "limit"))):
            raise ValueError(f"Incomplete example: {key}")
    if {key for e in examples.values() for key in e["blocks"]} != blocks.keys():
        raise ValueError("Each basic block must have an example")
    if {key for e in examples.values() for key in e["abilities"]} != abilities:
        raise ValueError("Each capability must have an example")

    def embed(path, start, end, content):
        text = path.read_text(encoding="utf-8")
        before, _, rest = text.partition(start)
        _, marker, after = rest.partition(end)
        if not marker:
            raise ValueError(f"Missing catalog markers in {path.name}")
        return before + start + content.replace("<", r"\u003c") + end + after

    handbook = ROOT / "docs/block-capabilities.html"
    payload = json.dumps(catalog, ensure_ascii=False, separators=(",", ":"))
    guides = {task: development_guide(catalog, task) for task in ("formula", "button_js", "block_code")}
    return {
        handbook: embed(handbook, '<script type="application/json" id="catalog">', '</script>', payload),
        builder: embed(builder, '/* guide:start */', '/* guide:end */', json.dumps(guides, ensure_ascii=False, indent=4)),
    }


if __name__ == "__main__":
    for path, content in catalog_outputs().items():
        if content != path.read_text(encoding="utf-8"):
            path.write_text(content, encoding="utf-8")
            print("Updated", path.relative_to(ROOT))
