"""Create a new, editable traffic demo in a running local CanvasDesk center."""
import argparse
from http.client import HTTPConnection
import json
from pathlib import Path


def project():
    source = (Path(__file__).resolve().parents[1] / "templates/traffic.html").read_text("utf-8")
    css = source.split("<style>", 1)[1].split("</style>", 1)[0]
    js = source.split("<script>", 1)[1].split("</script>", 1)[0]
    blocks = []
    for panel, title in [("overview", "访问趋势"), ("source", "访问来源"), ("page", "入口页面"),
                         ("region", "访客地区"), ("device", "设备系统")]:
        overview = panel == "overview"
        blocks.append(dict(type="custom-code", id="traffic_" + panel, title=title,
                           span=12 if overview else 6, visible=True,
                           config=dict(mode="sandbox-js", height=450 if overview else 310,
                                       html=f'<section data-panel="{panel}"></section>', css=css, js=js)))
    home = "workspace_home"
    page = dict(id=home, name="站点分析", schemaVersion="1.0.0", pageMode="workspace", plugins={}, blocks=blocks)
    app = dict(home=home, layout="board", theme="minimal", menu=[
        dict(id=home, label=page["name"], icon="home"),
        dict(id="metrics_watch", label="实时指标监控", icon="bolt", hidden=True),
        dict(id="multitable", label="双表联动看板", icon="chart", hidden=True)
    ])
    return dict(name="站点分析 · 模拟看板", engine="sqlite", pages={home: page}, application=app)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在指定本机项目中心新建一份独立的 SQLite 站点分析样例。")
    parser.add_argument("--port", type=int, required=True, help="本机 CanvasDesk 项目中心端口")
    args = parser.parse_args()
    conn = HTTPConnection("127.0.0.1", args.port, timeout=10)
    conn.request("POST", "/projects", json.dumps(project()).encode(), {"Content-Type": "application/json"})
    response = conn.getresponse()
    result = json.load(response)
    if response.status != 201:
        raise SystemExit(result.get("error", response.status))
    print(result["url"] + "run")
    print(result["url"] + "edit")
