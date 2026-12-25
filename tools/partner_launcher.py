"""Local-only Windows partner build. Formal DB starts empty; --demo uses isolated demo DB."""
from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import threading
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if (ROOT / "app").is_dir() and str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

from backend import APP_VERSION
from backend.report_exporter import generate_latex_report, generate_printable_html_report
from backend.server import FRONTEND_DIR, WorkbenchService, make_handler

TITLE = "力台数据解读工作台  ·  " + APP_VERSION
LOCAL = "127.0.0.1"


def self_test() -> str:
    """Exercise the shipped runtime and assets without opening a port, window or user database."""
    assert "btn-role-visual" in (FRONTEND_DIR / "index.html").read_text("utf8")
    for asset in (
        "styles.css", "coach.css", "coach.ico", "js/api.js", "js/app.js",
        "js/charts.js", "js/athlete-overview.js", "js/progress-report.js",
        "js/coach-guidance.js", "js/team-monitor.js", "js/coach-tools.js", "js/offline.js",
    ):
        assert (FRONTEND_DIR / asset).stat().st_size
    with tempfile.TemporaryDirectory() as folder:
        # 1. Formal database defaults to 0 athletes and 0 reference candidates
        formal_path = Path(folder) / "正式" / "workbench.db"
        formal = WorkbenchService(formal_path)
        assert len(formal.db.list_athletes()) == 0
        assert len(formal._collect_team_healthy_matrix()) == 0

        # 2. Demo database is strictly isolated and explicitly seeded with 6 fictional athletes
        demo_path = Path(folder) / "演示" / "demo_workbench.db"
        work = WorkbenchService(demo_path, seed_demo=True)
        dashboard = work.get_squad_overview()
        roster = dashboard["roster"]
        assert len(dashboard["monitor_catalog"]) >= 9
        assert all(r["data_origin"] == "demo" and r["monitor_metrics"] for r in roster)
        preview = formal.reviewed_import({"action": "preview", "csv_text": "athlete_id,bw_kg,cmj_h_cm\ncheck,70,40"})
        assert preview["eligible"] == 1 and not formal.db.list_athletes()
        assert len(roster) == 6 and {r["athlete"]["id"] for r in roster} == {"ATH_" + k for k in "ABCDEF"}
        assert len(formal.db.list_athletes()) == 0

        assert work.ingest_summary(dict(
            athlete_id="demo7", athlete_name="模拟七", sex="male", bw_kg=80,
            sq_1rm=164, cmj_h_cm=52, cmj_height_method="ft", sj_h_cm=45, sj_height_method="ft",
        ))["accepted"]
        check = WorkbenchService(demo_path).get_athlete_analysis("demo7")
        assert check["coach_brief"]["tiers"]["regular"]["conversion"]["grade"] == "力量转化一般"
        for export in (generate_printable_html_report, generate_latex_report):
            report = export(check["athlete"], check["diagnosis"], check["prescription"])
            assert "模拟七" in report
        waves = work.ingest_waveform({"demo_mode": "healthy_elite", "fs": 1000})
        assert waves["waveform"]["series"]["t_ms"]
        json.dumps(check, allow_nan=False)
        make_handler(work)
    return "OK " + APP_VERSION


def control_panel(url: str) -> None:
    import tkinter as tk
    root = tk.Tk()
    root.title(TITLE)
    root.iconbitmap(str(FRONTEND_DIR / "coach.ico"))
    root.resizable(False, False)
    root.configure(bg="#f3f7fc")
    font = "Microsoft YaHei UI"
    tk.Label(root, text="力台工作台已就绪", font=(font, 17, "bold"), bg="#10233f",
             fg="white", anchor="w", padx=26, pady=18).pack(fill="x")
    tk.Label(root, text="仅此电脑可访问   ·   数据保存在本机\n使用期间请保留此窗口，可以最小化。",
             font=(font, 11), fg="#24405c", bg="#f3f7fc", justify="left").pack(padx=25, pady=(20, 10), anchor="w")
    field = tk.Entry(root, font=("Consolas", 12), width=38, justify="center", relief="flat")
    field.insert(0, url)
    field.configure(state="readonly", readonlybackground="white")
    field.pack(padx=25, ipady=6)
    row = tk.Frame(root, bg="#f3f7fc")
    row.pack(fill="x", padx=25, pady=22)
    tk.Button(row, text="打开工作台", command=lambda: webbrowser.open(url), bg="#165bb2", fg="white",
              relief="flat", font=(font, 11, "bold"), padx=22, pady=6).pack(side="left")
    tk.Button(row, text="关闭并退出", command=root.destroy, relief="flat",
              font=(font, 11), padx=18, pady=6).pack(side="right")
    root.after(100, lambda: webbrowser.open(url))
    root.mainloop()


def main() -> None:
    os.environ.pop("FP_ORIGIN", None)
    os.environ.pop("FP_ADMIN_TOKEN", None)
    os.environ.pop("FP_ACCESS_TOKEN", None)
    is_demo = "--demo" in sys.argv
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ForcePlatformPartner"
    db_file = base / ("demo_workbench.db" if is_demo else "workbench.db")
    service = WorkbenchService(db_file, seed_demo=is_demo)
    with ThreadingHTTPServer((LOCAL, 0), make_handler(service)) as server:
        url = f"http://{LOCAL}:{server.server_port}/"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            try:
                control_panel(url)
            except (ImportError, RuntimeError, OSError):
                webbrowser.open(url)
                ctypes.windll.user32.MessageBoxW(
                    None, f"工作台已启动\n{url}\n使用期间请保留此窗口。点击确定退出工作台。", TITLE, 0x40
                )
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        try:
            Path("self-test.txt").write_text(self_test(), encoding="utf8")
        except Exception:
            import traceback
            Path("self-test.txt").write_text(traceback.format_exc(), encoding="utf8")
            sys.exit(1)
    else:
        try:
            main()
        except Exception as exc:
            ctypes.windll.user32.MessageBoxW(None, "启动失败，请先完整解压，再重新打开。\n" + str(exc), TITLE, 0x10)
