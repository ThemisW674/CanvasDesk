"""Build the offline desktop lesson view from the same sources as the standalone guide."""
import base64
import hashlib
import json
import re
from pathlib import Path


def write_guide(root: Path, target: Path, version: str):
    learn = root / "docs/learn"
    samples = root / "scripts/learn"

    def read(file):
        return (learn / file).read_text("utf-8")

    def encode(data):
        return base64.b64encode(data).decode("ascii")

    # A separate practice document uses its own in-memory storage, never a project.
    practice = (root / "prototypes/canvasdesk-builder-v1.html").read_text("utf-8")
    replacements = {
        "<head>": """<head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-hashes' @@SCRIPTS@@; img-src data: blob:; font-src data:; base-uri 'none'; form-action 'none'">""",
        "function mountStorage(write, targetId = '') {": "function mountStorage(write, targetId = '') {\n    return write?Promise.reject(new Error('练习画布不保存挂载记录')):Promise.resolve([]);",
        "new BroadcastChannel(groupShelf)": "null",
        "const hostContext = /*PROJECT_CONTEXT*/null;": read("practice.js") + "\n  const hostContext = null;",
    }
    for anchor, value in replacements.items():
        if anchor not in practice or (anchor != "<head>" and practice.count(anchor) != 1):
            raise ValueError("Check learning workspace integration: " + anchor)
        practice = practice.replace(anchor, value, 1)

    # Native drag-and-drop needs the trusted builder in the same origin. Pin the
    # exact inline script and dialog handlers, with network and plugins disabled.
    practice = practice.replace("使用指南", "操作指南")
    markup, script = practice.split("\n<script>\n", 1)
    handlers = re.findall(r' onclick="([^"]+)"', markup)
    allowed = ["\n" + script.split("</script>", 1)[0], *sorted(set(handlers))]
    hashes = ["'sha256-" + encode(hashlib.sha256(s.encode()).digest()) + "'" for s in allowed]
    practice = practice.replace("@@SCRIPTS@@", " ".join(hashes))

    timing = json.loads(read("timeline.json"))
    start = 0
    for chapter in timing:
        chapter["start"] = start
        start += chapter["seconds"]
    if len(timing) != 8 or start != 105:
        raise ValueError("Unexpected lesson sequence")
    for chapter in json.loads(read("extra.json")):
        chapter.update(id=len(timing) + 1, start=start, seconds=9,
                       notes=[step[:2] for step in chapter["steps"]])
        timing.append(chapter)
        start += chapter["seconds"]
    demo = {"timing": timing, "py": (samples / "budget.py").read_text("utf-8"),
            "js": (samples / "budget.js").read_text("utf-8")}
    scripts = "\n".join(read(name) for name in ("scenes.js", "player.js", "coach.js", "guide.js"))
    html = read("index.html").replace("CanvasDesk 0.9.6", "CanvasDesk " + version)
    html = html.replace("八段演示", "全部演示").replace("连续看完八节", "连续观看全部章节")
    html = html.replace('sandbox="allow-scripts allow-modals"', 'sandbox="allow-scripts allow-modals allow-same-origin"')
    html = html.replace("仅本页有效，刷新后重置。创建项目、后台试算和发布请使用客户端。", "退出指南后练习清空。创建项目、后台试算和发布请返回工作区。")
    html = html.replace('<header class="mast">', '<header class="mast"><button class="flat" id="returnDesk">‹ 返回工作区</button>')
    html = html.replace('<h3>演示来源</h3>', '<h3>演示来源</h3><a href="/docs/block-capabilities.html" target="_blank" rel="noopener">积木能力清单与组合示例 ↗</a>')
    html = html.replace('<link rel="stylesheet" href="guide.css">', "<style>" + read("guide.css") + "</style>")
    html = html.replace('<script src="guide.js"></script>', "<script>" + scripts + "</script>")
    html = html.replace('<script id="videoData" type="text/plain">@@VIDEO@@</script>', '')
    html = html.replace(html[html.index("<video "):html.index("</video>")+8],
                        '<canvas id="scene" width="1920" height="1080" aria-label="基础操作示意动画"></canvas>')
    html = html.replace("@@ICON@@", encode((root / "desktop/icons/icon.png").read_bytes()))
    html = html.replace("@@DEMO@@", json.dumps(demo, ensure_ascii=False).replace("<", "\\u003c"))
    html = html.replace("@@PRACTICE@@", encode(practice.encode()))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
