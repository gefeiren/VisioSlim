"""One-click portable Windows ZIP release builder using PyInstaller."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from visio_slim.shortcut import generate_app_icon

EXCLUDED_MODULES: tuple[str, ...] = (
    "tkinter",
    "unittest",
    "test",
    "pydoc",
    "PyQt5.QtWebEngine",
    "PyQt5.QtWebEngineWidgets",
    "PyQt5.QtMultimedia",
    "PyQt5.QtQml",
    "PyQt5.QtQuick",
    "PyQt5.QtSql",
    "PyQt5.QtNetwork",
    "PyQt5.QtBluetooth",
    "PyQt5.QtLocation",
    "PyQt5.QtPositioning",
    "PyQt5.QtSensors",
    "PyQt5.QtSerialPort",
    "PyQt5.QtSvg",
    "PyQt5.QtTest",
    "PyQt5.QtXml",
    "PyQt5.QtDesigner",
    "PyQt5.QtHelp",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
)

INSTALL_SHORTCUT_BAT = """@echo off
chcp 65001 >nul
start "" /wait "%~dp0VisioSlim.exe" --install-shortcut
if %errorlevel% equ 0 (
    echo 已在开始菜单创建 VisioSlim 快捷方式。
) else (
    echo 创建快捷方式失败，请检查权限后重试。
)
pause
"""

UNINSTALL_SHORTCUT_BAT = """@echo off
chcp 65001 >nul
start "" /wait "%~dp0VisioSlim.exe" --uninstall-shortcut
if %errorlevel% equ 0 (
    echo 已移除开始菜单中的 VisioSlim 快捷方式。
) else (
    echo 移除快捷方式失败。
)
pause
"""

README_PORTABLE_TXT = """VisioSlim 便携版

1. 将整个 VisioSlim 文件夹解压到任意目录。
2. 双击 VisioSlim.exe 启动程序，拖入 .vsdx 文件即可检查并瘦身。
3. 原文件保持只读，瘦身结果默认另存为同目录下的 *_slim.vsdx。
4. 如需在开始菜单搜索启动，双击运行“创建开始菜单快捷方式.bat”。
5. 卸载时先运行“移除开始菜单快捷方式.bat”，再删除本文件夹即可。
"""


def read_project_version(project_root: Path = PROJECT_ROOT) -> str:
    """Read [project].version from pyproject.toml."""
    pyproject = project_root / "pyproject.toml"
    with pyproject.open("rb") as fh:
        data = tomllib.load(fh)
    return str(data["project"]["version"])


def build_pyinstaller_args(
    project_root: Path = PROJECT_ROOT,
    icon_path: Path | None = None,
    dist_dir: Path | None = None,
    work_dir: Path | None = None,
) -> list[str]:
    """Build the PyInstaller CLI argument list for a lean --onedir --windowed build."""
    root = project_root.resolve()
    ico = (icon_path or (root / "assets" / "visio_slim.ico")).resolve()
    dist = (dist_dir or (root / "dist")).resolve()
    work = (work_dir or (root / "build" / "pyinstaller")).resolve()
    entry = root / "launch_visioslim.pyw"

    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--name",
        "VisioSlim",
        "--distpath",
        str(dist),
        "--workpath",
        str(work),
        "--specpath",
        str(work),
        "--paths",
        str(root / "src"),
        "--icon",
        str(ico),
        "--add-data",
        f"{ico}{os.pathsep}assets",
    ]
    for mod in EXCLUDED_MODULES:
        args.extend(["--exclude-module", mod])
    args.append(str(entry))
    return args


def write_portable_extras(bundle_dir: Path, icon_path: Path | None = None) -> list[Path]:
    """Write helper .bat scripts, concise README txt, and icon copy into the bundle directory."""
    bundle_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    files = {
        "创建开始菜单快捷方式.bat": INSTALL_SHORTCUT_BAT,
        "移除开始菜单快捷方式.bat": UNINSTALL_SHORTCUT_BAT,
        "使用说明.txt": README_PORTABLE_TXT,
    }
    for filename, content in files.items():
        target = bundle_dir / filename
        target.write_text(content, encoding="utf-8", newline="\r\n")
        written.append(target)

    # Ensure assets/visio_slim.ico also sits directly under app_dir/assets for .lnk IconLocation
    if icon_path is not None and icon_path.is_file():
        dst_icon = bundle_dir / "assets" / "visio_slim.ico"
        dst_icon.parent.mkdir(parents=True, exist_ok=True)
        dst_icon.write_bytes(icon_path.read_bytes())
        written.append(dst_icon)

    return written


def package_portable_zip(bundle_dir: Path, zip_path: Path, top_folder: str = "VisioSlim") -> tuple[Path, int, str]:
    """Compress bundle_dir into a portable ZIP with a clean top-level folder and compute SHA-256."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_dir():
                continue
            rel = file_path.relative_to(bundle_dir).as_posix()
            zf.write(file_path, arcname=f"{top_folder}/{rel}")

    sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    return zip_path, zip_path.stat().st_size, sha256


def main() -> int:
    version = read_project_version(PROJECT_ROOT)
    icon_path = generate_app_icon(PROJECT_ROOT / "assets" / "visio_slim.ico")
    print(f"[1/3] 图标已就绪: {icon_path}")

    cmd = build_pyinstaller_args(PROJECT_ROOT, icon_path=icon_path)
    print(f"[2/3] 运行 PyInstaller 构建 VisioSlim v{version}...")
    proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=False)
    if proc.returncode != 0:
        print("PyInstaller 构建失败。", file=sys.stderr)
        return proc.returncode

    bundle_dir = PROJECT_ROOT / "dist" / "VisioSlim"
    write_portable_extras(bundle_dir, icon_path=icon_path)

    zip_path = PROJECT_ROOT / "dist" / f"VisioSlim-v{version}-win64-portable.zip"
    print(f"[3/3] 打包便携版 ZIP: {zip_path}")
    out_zip, size_bytes, sha256 = package_portable_zip(bundle_dir, zip_path)

    size_mb = size_bytes / (1024 * 1024)
    print(f"构建完成: {out_zip}")
    print(f"体积: {size_mb:.2f} MB ({size_bytes:,} bytes)")
    print(f"SHA-256: {sha256}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
