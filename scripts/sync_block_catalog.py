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
    presets = catalog["presets"]
    homes = set(re.findall(r'data-family="([^"]+)"', source))
    providers, directions, standalone = {}, {}, {}
    for key, spec in presets.items():
        if not re.fullmatch(r"[a-z][a-z0-9-]*",key) or type(spec.get("version")) is not int or spec["version"]<1:
            raise ValueError(f"Invalid preset: {key}")
        if spec.get("mobile") not in ("priority","pair","wrap","summary","tiles","stack"):
            raise ValueError(f"Missing mobile strategy: {key}")
        if spec["kind"]=="property" and spec["value"] not in catalog["properties"][spec["property"]]["choices"]:
            raise ValueError(f"Invalid property preset: {key}")
        family, provider = spec.get("family"), spec.get("requires")
        if spec.get("surface"):
            if family not in homes or spec["kind"] not in ("toolbar","counter","property"):
                raise ValueError(f"Invalid native surface preset: {key}")
        elif spec.get("sample") or (provider and family):
            if not family or not provider or not spec.get("sample") or spec["kind"] not in ("view","native"):
                raise ValueError(f"Incomplete mounted preset: {key}")
            if providers.setdefault(provider,family) != family:
                raise ValueError(f"Renderer assigned to two families: {provider}")
            if family not in homes and standalone.setdefault(family,provider) != provider:
                raise ValueError(f"Ambiguous standalone family: {family}")
            directions[provider] = directions.get(provider,0) + 1
        elif family and family not in homes:
            raise ValueError(f"Unknown preset family: {family}")
        if spec.get("section"):
            children = [presets[n] for n in spec["section"]]
            if not (2 <= len(children) <= 4 and all(d.get("surface") and d.get("sample") for d in children)
                    and {k:v for d in children for k,v in d["params"].items()} == spec["params"]):
                raise ValueError(f"Invalid component section: {key}")
        for port,ref in spec.get("bind",{}).items():
            source=presets[ref["preset"]]
            if source["version"]!=ref["version"] or source["outputs"][ref["output"]]!=spec["inputs"][port]:
                raise ValueError(f"Incompatible preset binding: {key}.{port}")
    switchable = {provider for provider,count in directions.items() if count > 1}
    if switchable != set(catalog["properties"]["familyPreset"]["types"]):
        raise ValueError("Align familyPreset types with switchable mounted presets")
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
        output = before + start + content.replace("<", r"\u003c") + end + after
        if path == builder:
            presets=",\n    ".join(json.dumps(key)+":"+json.dumps(spec,ensure_ascii=False,separators=(",",":"))
                                  for key,spec in catalog["presets"].items()).replace("<", r"\u003c")
            output,count=re.subn(r"/\* presets:start \*/.*?/\* presets:end \*/",
                lambda _: "/* presets:start */{\n    "+presets+"\n  }/* presets:end */",output,flags=re.S)
            if count!=1:
                raise ValueError("Missing preset registry")
            props=json.dumps(catalog["properties"],ensure_ascii=False,indent=4).replace("<", r"\u003c")
            output, count = re.subn(r"/\* properties:start \*/.*?/\* properties:end \*/",
                lambda _: "/* properties:start */"+props+"/* properties:end */", output, flags=re.S)
            if count != 1:
                raise ValueError("Missing block property registry")
            book=json.dumps(catalog["designGuides"],ensure_ascii=False,indent=4).replace("<", r"\u003c")
            output,count=re.subn(r"/\* design:start \*/.*?/\* design:end \*/",
                lambda _: "/* design:start */"+book+"/* design:end */",output,flags=re.S)
            if count != 1:
                raise ValueError("Missing design guides")
        return output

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
