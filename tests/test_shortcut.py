"""Unit tests for icon generation, source/frozen shortcut specs, and portable release helpers."""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

from PIL import Image

from visio_slim.shortcut import (
    APP_USER_MODEL_ID,
    build_shortcut_spec,
    generate_app_icon,
    get_icon_path,
    resolve_pythonw_executable,
)


def _load_build_release_module():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "build_release.py"
    spec = importlib.util.spec_from_file_location("build_release", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generate_app_icon_creates_valid_multi_size_ico(tmp_path: Path) -> None:
    icon_file = generate_app_icon(tmp_path / "assets" / "visio_slim.ico")
    assert icon_file.is_file()
    assert icon_file.stat().st_size > 1000

    with Image.open(icon_file) as img:
        assert img.format == "ICO"
        assert img.size[0] >= 32 and img.size[1] >= 32


def test_build_shortcut_spec_source_mode_uses_pythonw_and_launcher(tmp_path: Path) -> None:
    fake_root = tmp_path / "VisioSlim"
    fake_root.mkdir()
    launcher = fake_root / "launch_visioslim.pyw"
    launcher.write_text("# launcher", encoding="utf-8")

    fake_py_dir = tmp_path / "pybin"
    fake_py_dir.mkdir()
    fake_python = fake_py_dir / "python.exe"
    fake_pythonw = fake_py_dir / "pythonw.exe"
    fake_python.write_bytes(b"")
    fake_pythonw.write_bytes(b"")

    assert resolve_pythonw_executable(fake_python) == fake_pythonw.resolve()

    spec = build_shortcut_spec(
        project_root=fake_root,
        start_menu_dir=tmp_path / "StartMenu",
        desktop_dir=tmp_path / "Desktop",
        include_desktop=True,
        python_exe=fake_python,
        frozen=False,
    )

    assert spec.target == fake_pythonw.resolve()
    assert "launch_visioslim.pyw" in spec.arguments
    assert spec.working_dir == fake_root.resolve()
    assert spec.icon_path == fake_root.resolve() / "assets" / "visio_slim.ico"
    assert spec.start_menu_lnk == tmp_path / "StartMenu" / "VisioSlim.lnk"
    assert spec.desktop_lnk == tmp_path / "Desktop" / "VisioSlim.lnk"
    assert spec.app_user_model_id == APP_USER_MODEL_ID


def test_build_shortcut_spec_frozen_mode_targets_exe_directly_and_resolves_meipass_icon(tmp_path: Path) -> None:
    app_dir = tmp_path / "portable" / "VisioSlim"
    app_dir.mkdir(parents=True)
    fake_exe = app_dir / "VisioSlim.exe"
    fake_exe.write_bytes(b"MZ")

    # Case 1: icon only exists under _MEIPASS fallback
    meipass_dir = app_dir / "_internal"
    meipass_icon = meipass_dir / "assets" / "visio_slim.ico"
    meipass_icon.parent.mkdir(parents=True)
    meipass_icon.write_bytes(b"ICO")

    resolved_fallback = get_icon_path(app_dir, frozen=True, executable=fake_exe, meipass=meipass_dir)
    assert resolved_fallback == meipass_icon.resolve()

    # Case 2: icon under app_dir/assets takes priority over _MEIPASS
    primary_icon = app_dir / "assets" / "visio_slim.ico"
    primary_icon.parent.mkdir(parents=True)
    primary_icon.write_bytes(b"ICO")

    spec = build_shortcut_spec(
        start_menu_dir=tmp_path / "StartMenu",
        desktop_dir=tmp_path / "Desktop",
        include_desktop=True,
        python_exe=fake_exe,
        frozen=True,
        meipass=meipass_dir,
    )
    assert spec.target == fake_exe.resolve()
    assert spec.arguments == ""
    assert spec.working_dir == app_dir.resolve()
    assert spec.icon_path == primary_icon.resolve()
    assert spec.start_menu_lnk == tmp_path / "StartMenu" / "VisioSlim.lnk"
    assert spec.desktop_lnk == tmp_path / "Desktop" / "VisioSlim.lnk"


def test_build_release_helpers_generate_extras_args_and_portable_zip(tmp_path: Path) -> None:
    mod = _load_build_release_module()

    import visio_slim
    version = mod.read_project_version()
    assert version == visio_slim.__version__

    ico = generate_app_icon(tmp_path / "visio_slim.ico")
    cmd = mod.build_pyinstaller_args(icon_path=ico, dist_dir=tmp_path / "dist", work_dir=tmp_path / "work")
    assert "--onedir" in cmd
    assert "--windowed" in cmd
    assert "PyQt5.QtWebEngine" in cmd
    assert "tkinter" in cmd

    bundle_dir = tmp_path / "dist" / "VisioSlim"
    bundle_dir.mkdir(parents=True)
    (bundle_dir / "VisioSlim.exe").write_bytes(b"FAKE_EXE")
    mod.write_portable_extras(bundle_dir, icon_path=ico)

    assert (bundle_dir / "创建开始菜单快捷方式.bat").is_file()
    assert (bundle_dir / "移除开始菜单快捷方式.bat").is_file()
    assert (bundle_dir / "使用说明.txt").is_file()
    assert (bundle_dir / "assets" / "visio_slim.ico").is_file()
    assert "--install-shortcut" in (bundle_dir / "创建开始菜单快捷方式.bat").read_text(encoding="utf-8")
    assert "--uninstall-shortcut" in (bundle_dir / "移除开始菜单快捷方式.bat").read_text(encoding="utf-8")

    zip_out, size_bytes, sha256 = mod.package_portable_zip(
        bundle_dir, tmp_path / "dist" / f"VisioSlim-v{version}-win64-portable.zip"
    )
    assert zip_out.is_file()
    assert size_bytes > 0
    assert len(sha256) == 64

    with zipfile.ZipFile(zip_out, "r") as zf:
        names = set(zf.namelist())
        assert "VisioSlim/VisioSlim.exe" in names
        assert "VisioSlim/创建开始菜单快捷方式.bat" in names
        assert "VisioSlim/移除开始菜单快捷方式.bat" in names
        assert "VisioSlim/使用说明.txt" in names
        assert "VisioSlim/assets/visio_slim.ico" in names
