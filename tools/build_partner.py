"""Build the offline Windows release/demo package from a clean, verified staging tree."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
sys.path.insert(0, str(ROOT))

from app.backend import APP_VERSION  # noqa: E402
from app.backend.release_guard import (  # noqa: E402
    DEMO_SAMPLE_WHITELIST,
    FORBIDDEN_RELEASE_TOKENS,
    verify_offline_html,
    verify_release_tree,
)

EXE = "力台数据解读工作台"
OUT = f"ForcePlatform-{APP_VERSION}-Windows-x64"
FORBIDDEN_PERSONAL_TOKENS = FORBIDDEN_RELEASE_TOKENS
INSTRUCTIONS = rf"""力台数据解读工作台   {APP_VERSION}   |   Windows 10 / 11，64 位

1. 右键压缩包，选择“全部解压”。请保留 _internal 文件夹和程序的相对位置。
2. 双击“力台数据解读工作台.exe”。浏览器将自动打开。无需安装 Python，无需联网。
3. 使用期间保留启动窗口，可将它最小化。若浏览器没有自动打开，可用 Edge 或 Chrome 打开窗口中显示的地址。
4. 结束使用时，在启动窗口点击“关闭并退出”。关闭浏览器标签页不会停止本机服务。

若只想快速看合成样例，可先打开“免启动预览（只读）.html”，或使用 `--demo` 启动独立演示数据库。
正式录入和保存新成绩默认使用空白正式库。

建议演示顺序（`--demo` 演示库或只读预览）
先打开“队伍看板”，选择 CMJ 跳高，点击模拟队员 D 查看个人分析。可从“成长变化”查看历史趋势，或进“状态复核”和“专业分析”核对指标。
选模拟队员 A 查看优先复核的情形。两档标准可以切换，队内目标仅供训练参考。
点击“录入测试”，使用新编号录入自己的测试。没测的项目留空。下次选择同一队员，点击“录入复测”。导入表格时先预检，核对运动员、日期和可写入条数再确认。

数据与导出
当前 Windows 用户的正式记录保存在 %LOCALAPPDATA%\ForcePlatformPartner\workbench.db（默认空白）；
演示模式独立保存在 %LOCALAPPDATA%\ForcePlatformPartner\demo_workbench.db，两者互不混用。
需要备份或移交时，请先退出程序，再处理该文件。重新解压程序不会清空本机已有记录。
“训练决策”可导出全队 PNG 或 SVG，“数据可视化”可另存图表。打印时可选择另存为 PDF。导出的离线网页为只读副本。
导出可能包含姓名和测试成绩，请仅交给获授权的人员。产品用于训练观察，不能代替医疗诊断。
"""


def stage_backend(staging: Path) -> None:
    dst = staging / "backend"
    dst.mkdir(parents=True, exist_ok=True)
    # The build-time scanner contains the denylist itself. It must never ship with the runtime.
    sources = [(file, dst / file.name) for file in sorted((APP / "backend").glob("*.py"))
               if file.name != "release_guard.py"]
    sources.append((ROOT / "tools/partner_launcher.py", staging / "launcher.py"))
    for file, target in sources:
        text = file.read_text("utf-8")
        if any(tok in text for tok in FORBIDDEN_PERSONAL_TOKENS):
            raise ValueError(f"Forbidden personal/school token found in {file.name}")
        target.write_text(text, encoding="utf-8")


def prepare_files(directory: Path) -> dict[str, str]:
    public = directory / "_internal" / "frontend"
    public.mkdir(parents=True, exist_ok=True)
    for name in (
        "index.html", "styles.css", "coach.css", "coach.ico", "js/app.js",
        "js/charts.js", "js/athlete-overview.js", "js/progress-report.js",
        "js/coach-guidance.js", "js/team-monitor.js", "js/coach-tools.js", "js/offline.js", "js/api.js",
    ):
        src, target = APP / "frontend" / name, public / name
        target.parent.mkdir(exist_ok=True)
        data = src.read_bytes()
        for tok in FORBIDDEN_PERSONAL_TOKENS:
            if tok.encode("utf-8") in data:
                raise ValueError(f"Personal/school token '{tok}' in {name}")
        target.write_bytes(data)
    (directory / "先读我.txt").write_text(INSTRUCTIONS, encoding="utf-8-sig")
    notices = directory / "_internal" / "notices"
    notices.mkdir(exist_ok=True)
    # Pin copied license text to the installed upstream files, not to the staged output.
    digests = {}

    def copy_notice(source: Path, name: str) -> str:
        target = notices / name
        raw = source.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        rel = target.relative_to(directory).as_posix()
        if rel in digests and digests[rel] != digest:
            target = notices / (digest[:10] + "-" + name)
        target.write_bytes(raw)
        digests[target.relative_to(directory).as_posix()] = digest
        return digest

    lic_py = Path(sys.base_prefix) / "LICENSE.txt"
    if lic_py.is_file():
        copy_notice(lic_py, "Python.txt")
    import importlib.metadata
    for package in ("numpy", "scipy", "pillow", "pyinstaller"):
        try:
            dist = importlib.metadata.distribution(package)
        except importlib.metadata.PackageNotFoundError:
            continue
        for resource in dist.files or ():
            if ".dist-info/" in str(resource) and any(s in resource.name.lower() for s in ("license", "copying")):
                digest = copy_notice(dist.locate_file(resource), package + "-" + resource.name)
                digests["_internal/" + resource.as_posix()] = digest
    return digests


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("build_dir", type=Path)
    parser.add_argument("--assets-only", action="store_true", help="Refresh frontend in an existing build.")
    args = parser.parse_args()
    build = args.build_dir.resolve()
    staging = build / "src"
    directory = build / "dist" / EXE
    if not args.assets_only:
        stage_backend(staging)
        subprocess.run(
            [
                sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--onedir",
                "--noupx", "--name", EXE, "--icon", str(APP / "frontend/coach.ico"),
                "--distpath", str(build / "dist"), "--workpath", str(build / "work"),
                "--specpath", str(build), "--paths", str(staging),
                "--exclude-module", "matplotlib", "--exclude-module", "IPython",
                "--exclude-module", "pandas", "--exclude-module", "pytest",
                "--exclude-module", "torch", str(staging / "launcher.py"),
            ],
            cwd=staging,
            check=True,
        )
    license_digests = prepare_files(directory)
    demo = ROOT / "力台教练详解-演示版.html"
    if demo.is_file():
        data = demo.read_bytes()
        html_text = data.decode("utf-8", errors="ignore")
        guard_demo = verify_offline_html(html_text, context=demo.name)
        if not guard_demo["passed"] or b"btn-role-visual" not in data:
            raise ValueError(f"Only a current, synthetic offline demo can be shared: {guard_demo['violations']}")
        (directory / "免启动预览（只读）.html").write_bytes(data)
    guard_tree = verify_release_tree(directory, forbid_csv=True, license_digests=license_digests)
    if not guard_tree["passed"]:
        raise ValueError(f"Release directory failed security/whitelist guard: {guard_tree['violations']}")
    manifest_entries = []
    for f in sorted(directory.rglob("*")):
        if not f.is_file():
            continue
        if f.suffix.lower() in (".db", ".sqlite", ".csv", ".py", ".pyw", ".log", ".env"):
            raise ValueError(f"Unexpected file in build: {f.name}")
        rel = f.relative_to(directory).as_posix()
        manifest_entries.append({
            "path": rel,
            "bytes": f.stat().st_size,
            "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
        })
    manifest = {
        "app_version": APP_VERSION,
        "package_name": OUT,
        "sample_whitelist": list(DEMO_SAMPLE_WHITELIST),
        "release_guard_passed": True,
        "files": manifest_entries,
    }
    (directory / "release_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    archive = build / (OUT + ".zip")
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=7) as z:
        for f in sorted(directory.rglob("*")):
            if not f.is_file():
                continue
            if f.suffix.lower() in (".db", ".sqlite", ".csv", ".py", ".pyw", ".log", ".env"):
                raise ValueError(f"Unexpected file in build: {f.name}")
            z.write(f, Path(OUT) / f.relative_to(directory))
    print(archive, archive.stat().st_size, flush=True)


if __name__ == "__main__":
    main()
