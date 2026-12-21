"""
Silent Windows Desktop Application Launcher for Force Plate Biomechanics Workbench.
Starts the local deterministic Python Black-Box API server (without console popup),
waits for /api/v1/health, and opens Microsoft Edge or Google Chrome in native
frameless --app desktop software mode.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

HOST = "127.0.0.1"
PORT = 18765
BASE_URL = f"http://{HOST}:{PORT}"
HEALTH_URL = f"{BASE_URL}/api/v1/health"

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_DIR = ROOT_DIR / "app"
PROFILE_DIR = ROOT_DIR / "data" / "app_window_profile"

if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def service_version() -> str | None:
    try:
        from backend import standards

        # Always reach the local workbench directly, including when a system proxy is offline.
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with direct.open(HEALTH_URL, timeout=1.5) as resp:
            info = json.load(resp)
            desired = "gateway" if "--gateway" in sys.argv else "research"
            if (
                info.get("service") == "force-plate-biomechanics-workbench"
                and info.get("status") == "ok"
                and info.get("mode") == desired
            ):
                if info.get("standards_version") != standards.VERSION:
                    return "legacy-standards"
                if desired == "research" and not info.get("has_progress_report"):
                    return "legacy-no-progress"
                return info.get("version", "legacy")
            return None
    except (OSError, ValueError, AttributeError):
        return None


def is_server_healthy() -> bool:
    from backend import APP_VERSION
    return service_version() == APP_VERSION


def find_python_executable() -> str:
    # Prefer pythonw.exe on Windows so backend starts with zero console flash
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        pw = exe.with_name("pythonw.exe")
        if pw.exists():
            return str(pw)
    return str(exe)


def start_backend_if_needed() -> None:
    global PORT, BASE_URL, HEALTH_URL
    # A detached previous build can survive closing its window. Leave it alone.
    free = None
    # Keep the web bookmark stable across restarts, without taking over other services.
    for candidate in (18767, 18765, 18766, *range(18768, 18785)):
        PORT = candidate
        BASE_URL = f"http://{HOST}:{PORT}"
        HEALTH_URL = f"{BASE_URL}/api/v1/health"
        with socket.socket() as probe:
            probe.settimeout(0.15)
            if probe.connect_ex((HOST, PORT)) != 0:
                if free is None:
                    free = PORT
                continue
        if is_server_healthy():
            return
    if free is None:
        raise RuntimeError("本地工作台端口已满，请关闭不用的旧版本后重试。")
    PORT = free
    BASE_URL = f"http://{HOST}:{PORT}"
    HEALTH_URL = f"{BASE_URL}/api/v1/health"

    py_exe = find_python_executable()
    creation_flags = 0
    if os.name == "nt":
        creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS

    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP_DIR)

    subprocess.Popen(
        [py_exe, "-m", "backend.server", str(PORT)]
        + ([] if "--gateway" in sys.argv else ["--research"])
        + (["--demo"] if "--demo" in sys.argv else []),
        cwd=str(APP_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        creationflags=creation_flags,
    )

    # Wait up to 8 seconds for server readiness
    deadline = time.time() + 8.0
    while time.time() < deadline:
        if is_server_healthy():
            return
        time.sleep(0.15)
    raise RuntimeError("本地服务未能启动，请检查 Python 依赖或稍后重试。")


def find_chromium_app_browser() -> str | None:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LocalAppData", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    return None


def launch_desktop_window() -> None:
    view = "lab" if "--lab" in sys.argv else "overview"
    url = f"{BASE_URL}/?view={view}"
    if "--web" in sys.argv:
        if not webbrowser.open_new_tab(url):
            raise RuntimeError(f"请在浏览器地址栏打开 {url}")
        return
    browser = find_chromium_app_browser()
    if browser:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        args = [
            browser,
            f"--app={url}",
            f"--user-data-dir={PROFILE_DIR}",
            "--window-size=1480,920",
            "--no-first-run",
            "--disable-default-apps",
        ]
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)


if __name__ == "__main__":
    try:
        start_backend_if_needed()
        launch_desktop_window()
    except (OSError, RuntimeError) as error:
        if os.name != "nt":
            raise
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(error), "力台工作台启动失败", 0x10)
