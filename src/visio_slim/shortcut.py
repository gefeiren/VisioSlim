"""Windows Start Menu / Desktop silent shortcut registration and app icon generator."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw

APP_NAME = "VisioSlim"
APP_USER_MODEL_ID = "VisioSlim.Desktop.App"
APP_DESCRIPTION = "Visio (.vsdx) 体积检查与无损瘦身工具"
ICON_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


@dataclass(frozen=True)
class ShortcutSpec:
    """Resolved parameters for creating Windows .lnk shortcuts."""

    target: Path
    arguments: str
    working_dir: Path
    icon_path: Path
    start_menu_lnk: Path
    desktop_lnk: Path | None
    app_user_model_id: str = APP_USER_MODEL_ID
    description: str = APP_DESCRIPTION


def is_frozen_app() -> bool:
    """Return True when running inside a PyInstaller-packaged executable."""
    return bool(getattr(sys, "frozen", False))


def get_project_root(frozen: bool | None = None, executable: str | Path | None = None) -> Path:
    """Locate the VisioSlim application directory (works in both source and PyInstaller frozen modes)."""
    use_frozen = is_frozen_app() if frozen is None else frozen
    if use_frozen:
        return Path(executable or sys.executable).resolve().parent

    # src/visio_slim/shortcut.py -> parents[2] is project root
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "launch_visioslim.pyw").exists() or (candidate / "pyproject.toml").exists():
        return candidate
    return Path.cwd()


def get_icon_path(
    project_root: Path | None = None,
    *,
    frozen: bool | None = None,
    executable: str | Path | None = None,
    meipass: str | Path | None = None,
) -> Path:
    """Resolve assets/visio_slim.ico for both source checkout and PyInstaller frozen bundles."""
    use_frozen = is_frozen_app() if frozen is None else frozen
    root = (project_root or get_project_root(frozen=use_frozen, executable=executable)).resolve()
    primary = root / "assets" / "visio_slim.ico"
    if primary.exists() or not use_frozen:
        return primary

    bundle_base = meipass if meipass is not None else getattr(sys, "_MEIPASS", None)
    if bundle_base:
        bundled = Path(bundle_base).resolve() / "assets" / "visio_slim.ico"
        if bundled.exists():
            return bundled

    return primary


def generate_app_icon(target_path: Path | None = None) -> Path:
    """Programmatically generate a crisp multi-resolution VisioSlim .ico file using Pillow."""
    out_path = target_path or get_icon_path()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    margin = 28
    radius = 108
    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=radius,
        fill=255,
    )

    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    grad_draw = ImageDraw.Draw(grad)
    top_rgb = (37, 99, 235)     # #2563EB
    bot_rgb = (29, 78, 216)     # #1D4ED8
    span = size - 2 * margin
    for y in range(margin, size - margin):
        t = (y - margin) / max(1, span)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        grad_draw.line([(margin, y), (size - margin, y)], fill=(r, g, b, 255))

    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle(
        [margin + 4, margin + 4, size - margin - 4, size - margin - 4],
        radius=radius - 4,
        outline=(147, 197, 253, 90),
        width=6,
    )

    arrow_color = (219, 234, 254, 235)
    draw.polygon([(92, 224), (156, 256), (92, 288), (110, 256)], fill=arrow_color)
    draw.polygon([(420, 224), (356, 256), (420, 288), (402, 256)], fill=arrow_color)

    v_points = [
        (164, 148),
        (216, 148),
        (256, 294),
        (296, 148),
        (348, 148),
        (278, 372),
        (234, 372),
    ]
    draw.polygon(v_points, fill=(255, 255, 255, 255))

    dot_r = 20
    draw.ellipse([256 - dot_r, 114 - dot_r, 256 + dot_r, 114 + dot_r], fill=(74, 222, 128, 255))

    base_256 = img.resize((256, 256), Image.Resampling.LANCZOS)
    base_256.save(out_path, format="ICO", sizes=ICON_SIZES)
    return out_path


def resolve_pythonw_executable(python_exe: str | Path | None = None) -> Path:
    """Resolve pythonw.exe alongside the current Python executable for console-free GUI launch."""
    current = Path(python_exe or sys.executable).resolve()
    if current.name.lower() == "pythonw.exe":
        return current
    candidate = current.with_name("pythonw.exe")
    if candidate.exists():
        return candidate
    return current


def get_default_start_menu_dir() -> Path:
    """Return the current user's Windows Start Menu Programs directory."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def get_default_desktop_dir() -> Path:
    """Return the current user's Desktop directory."""
    return Path.home() / "Desktop"


def build_shortcut_spec(
    project_root: Path | None = None,
    start_menu_dir: Path | None = None,
    desktop_dir: Path | None = None,
    include_desktop: bool = False,
    python_exe: str | Path | None = None,
    frozen: bool | None = None,
    meipass: str | Path | None = None,
) -> ShortcutSpec:
    """Construct all paths and arguments required to register Windows .lnk shortcuts."""
    use_frozen = is_frozen_app() if frozen is None else frozen
    sm_dir = start_menu_dir or get_default_start_menu_dir()
    dt_dir = desktop_dir or get_default_desktop_dir()

    if use_frozen:
        exe_path = Path(python_exe or sys.executable).resolve()
        app_dir = (project_root or exe_path.parent).resolve()
        icon_path = get_icon_path(app_dir, frozen=True, executable=exe_path, meipass=meipass)
        return ShortcutSpec(
            target=exe_path,
            arguments="",
            working_dir=app_dir,
            icon_path=icon_path,
            start_menu_lnk=sm_dir / f"{APP_NAME}.lnk",
            desktop_lnk=(dt_dir / f"{APP_NAME}.lnk") if include_desktop else None,
        )

    root = (project_root or get_project_root(frozen=False)).resolve()
    launcher = root / "launch_visioslim.pyw"
    icon_path = get_icon_path(root, frozen=False)
    target = resolve_pythonw_executable(python_exe)
    arguments = f'"{launcher}"' if launcher.exists() else "-m visio_slim.ui"

    return ShortcutSpec(
        target=target,
        arguments=arguments,
        working_dir=root,
        icon_path=icon_path,
        start_menu_lnk=sm_dir / f"{APP_NAME}.lnk",
        desktop_lnk=(dt_dir / f"{APP_NAME}.lnk") if include_desktop else None,
    )


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _create_windows_lnk(lnk_path: Path, spec: ShortcutSpec) -> None:
    """Create a Windows .lnk shortcut using PowerShell WScript.Shell COM (zero extra dependencies)."""
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    icon_location = f"{spec.icon_path},0" if spec.icon_path.exists() else f"{spec.target},0"
    ps_script = (
        "$WshShell = New-Object -ComObject WScript.Shell; "
        f"$Shortcut = $WshShell.CreateShortcut({_ps_quote(str(lnk_path))}); "
        f"$Shortcut.TargetPath = {_ps_quote(str(spec.target))}; "
        f"$Shortcut.Arguments = {_ps_quote(spec.arguments)}; "
        f"$Shortcut.WorkingDirectory = {_ps_quote(str(spec.working_dir))}; "
        f"$Shortcut.Description = {_ps_quote(spec.description)}; "
        f"$Shortcut.IconLocation = {_ps_quote(icon_location)}; "
        "$Shortcut.Save();"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"创建快捷方式失败：{proc.stderr.strip() or proc.stdout.strip()}")


def install_start_menu_shortcut(
    desktop: bool = False,
    project_root: Path | None = None,
    start_menu_dir: Path | None = None,
    desktop_dir: Path | None = None,
) -> list[Path]:
    """Generate the app icon if needed and register Start Menu (and optional Desktop) shortcuts."""
    if sys.platform != "win32":
        raise RuntimeError("仅支持 Windows。")

    spec = build_shortcut_spec(
        project_root=project_root,
        start_menu_dir=start_menu_dir,
        desktop_dir=desktop_dir,
        include_desktop=desktop,
    )
    if not spec.icon_path.exists() and not is_frozen_app():
        generate_app_icon(spec.icon_path)

    created: list[Path] = []
    _create_windows_lnk(spec.start_menu_lnk, spec)
    created.append(spec.start_menu_lnk)

    if spec.desktop_lnk is not None:
        _create_windows_lnk(spec.desktop_lnk, spec)
        created.append(spec.desktop_lnk)

    return created


def uninstall_start_menu_shortcut(
    start_menu_dir: Path | None = None,
    desktop_dir: Path | None = None,
) -> list[Path]:
    """Remove VisioSlim shortcuts from Start Menu and Desktop if present."""
    sm_lnk = (start_menu_dir or get_default_start_menu_dir()) / f"{APP_NAME}.lnk"
    dt_lnk = (desktop_dir or get_default_desktop_dir()) / f"{APP_NAME}.lnk"

    removed: list[Path] = []
    for candidate in (sm_lnk, dt_lnk):
        if candidate.exists():
            candidate.unlink()
            removed.append(candidate)
    return removed
