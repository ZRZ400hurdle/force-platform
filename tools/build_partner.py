"""Build the offline Windows demo from a clean, sanitized staging tree."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
EXE = "力台数据解读工作台"
OUT = "ForcePlatform-3.5-Windows-x64"
INSTRUCTIONS = r"""力台数据解读工作台   3.5   |   Windows 10 / 11，64 位

1. 右键压缩包，选择“全部解压”。请保留 _internal 文件夹和程序的相对位置。
2. 双击“力台数据解读工作台.exe”。浏览器将自动打开。无需安装 Python，无需联网。
3. 使用期间保留启动窗口，可将它最小化。若浏览器没有自动打开，可用 Edge 或 Chrome 打开窗口中显示的地址。
4. 演示结束时，在启动窗口点击“关闭并退出”。关闭浏览器标签页不会停止本机服务。

若只想快速看样例，可先打开“免启动预览（只读）.html”。录入和保存新成绩需要运行 EXE。

建议演示顺序
先选模拟队员 D，在“疲劳与力学风险雷达”看本场状态，再到“负荷与短板决策参谋”浏览全队。也可打开“专业分析”核对指标。
选模拟队员 A 查看优先复核的情形。两档标准可以切换，队内目标仅供训练参考。
点击“录入测试”，使用新编号录入自己的测试。没测的项目留空。下次选择同一队员，点击“录入复测”。

数据与导出
内置 6 个模拟档案。当前 Windows 用户的记录保存在 %LOCALAPPDATA%\ForcePlatformPartner\workbench.db。
需要备份或移交时，请先退出程序，再处理该文件。重新解压程序不会清空本机已有记录。
“负荷与短板决策参谋”可导出全队 PNG 或 SVG，“数据可视化”可另存图表。打印时可选择另存为 PDF。导出的离线网页为只读副本。
导出可能包含姓名和测试成绩，请仅交给获授权的人员。产品用于训练观察，不能代替医疗诊断。
"""


def stage_backend(staging):
    dst = staging / "backend"
    dst.mkdir(parents=True, exist_ok=True)
    for file in (APP / "backend").glob("*.py"):
        text = file.read_text("utf-8")
        if file.name == "database.py":
            text = text.replace("        self._seed_xiong_if_missing()\n", "")
            text = text[:text.index("    def _seed_xiong_if_missing(")] + text[text.index("    def list_athletes("):]
            text = text.replace("CASE WHEN id = 'ATH_XIONG' THEN 0 ELSE 1 END, ", "")
            start = text.index("            seed_athletes = [")
            end = text.index("            for row in seed_athletes:", start)
            profiles = [
                ("ATH_" + k, "模拟队员 " + k, "#" + str(i).zfill(2), "模拟测试队", pos, "", "")
                for i, (k, pos) in enumerate(zip("ABCDEF", (
                    "basketball_forward", "basketball_guard", "basketball_forward",
                    "basketball_guard", "basketball_center", "football")), 1)]
            text = text[:start] + "            seed_athletes = " + repr(profiles) + "\n" + text[end:]
            text = text.replace("西南大学附中篮球队", "本地测试队")
        if any(x in text for x in ("熊教练", "ATH_XIONG", "跃力维度")):
            raise ValueError(f"Personal example found in {file.name}")
        (dst / file.name).write_text(text, encoding="utf-8")
    shutil.copyfile(ROOT / "tools/partner_launcher.py", staging / "launcher.py")


def prepare_files(directory):
    public = directory / "_internal" / "frontend"
    public.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "styles.css", "coach.css", "coach.ico", "js/app.js",
                 "js/charts.js", "js/athlete-overview.js", "js/progress-report.js", "js/coach-guidance.js", "js/coach-tools.js", "js/offline.js", "js/api.js"):
        src, target = APP / "frontend" / name, public / name
        target.parent.mkdir(exist_ok=True)
        data = src.read_bytes().replace(b"ATH_XIONG", b"ATH_D")
        if b"ATH_XIONG" in data or "熊教练".encode() in data:
            raise ValueError("Personal data in " + name)
        target.write_bytes(data)
    (directory / "先读我.txt").write_text(INSTRUCTIONS, encoding="utf-8-sig")
    notices = directory / "_internal" / "notices"
    notices.mkdir(exist_ok=True)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", notices / "Python.txt")
    import importlib.metadata
    for package in ("numpy", "scipy", "pyinstaller"):
        dist = importlib.metadata.distribution(package)
        for resource in dist.files:
            if ".dist-info/" in str(resource) and any(s in resource.name.lower() for s in ("license", "copying")):
                shutil.copyfile(dist.locate_file(resource), notices / (package + "-" + resource.name))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("build_dir", type=Path)
    parser.add_argument("--assets-only", action="store_true", help="Refresh frontend in an existing build.")
    args = parser.parse_args()
    build = args.build_dir.resolve()
    staging = build / "src"
    directory = build / "dist" / EXE
    if not args.assets_only:
        stage_backend(staging)
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--onedir",
                        "--noupx", "--name", EXE, "--icon", str(APP / "frontend/coach.ico"),
                        "--distpath", str(build / "dist"), "--workpath", str(build / "work"),
                        "--specpath", str(build), "--paths", str(staging),
                        "--exclude-module", "matplotlib", "--exclude-module", "IPython",
                        "--exclude-module", "pandas", "--exclude-module", "pytest",
                        "--exclude-module", "torch", str(staging / "launcher.py")],
                       cwd=staging, check=True)
    prepare_files(directory)
    demo = ROOT / "力台教练详解-演示版.html"
    if demo.is_file():
        data = demo.read_bytes()
        if "熊教练".encode() in data or b"ATH_XIONG" in data or b"btn-role-visual" not in data:
            raise ValueError("Only a current, synthetic offline demo can be shared.")
        (directory / "免启动预览（只读）.html").write_bytes(data)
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
