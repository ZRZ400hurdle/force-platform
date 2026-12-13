"""
Silent Windows Desktop Application Launcher for Force Plate Biomechanics Workbench.
Starts the local deterministic Python Black-Box API server (without console popup),
waits for /api/v1/health, and opens Microsoft Edge or Google Chrome in native
frameless --app desktop software mode.
"""

from __future__ import annotations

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


def is_server_healthy() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=0.6) as resp:
            return resp.status == 200
    except Exception:
        return False


def find_python_executable() -> str:
    # Prefer pythonw.exe on Windows so backend starts with zero console flash
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        pw = exe.with_name("pythonw.exe")
        if pw.exists():
            return str(pw)
    return str(exe)


def start_backend_if_needed() -> None:
    if is_server_healthy():
        return

    py_exe = find_python_executable()
    creation_flags = 0
    if os.name == "nt":
        creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS

    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP_DIR)

    subprocess.Popen(
        [py_exe, "-m", "backend.server", str(PORT)],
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
    browser = find_chromium_app_browser()
    if browser:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        args = [
            browser,
            f"--app={BASE_URL}",
            f"--user-data-dir={PROFILE_DIR}",
            "--window-size=1480,920",
            "--no-first-run",
            "--disable-default-apps",
        ]
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(BASE_URL)


if __name__ == "__main__":
    start_backend_if_needed()
    launch_desktop_window()
