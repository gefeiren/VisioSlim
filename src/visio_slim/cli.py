"""Thin CLI wrapper over VisioSlim core engine and Windows shortcut registration."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from visio_slim.core.models import SlimOptions
from visio_slim.core.opc import format_bytes
from visio_slim.core.pipeline import inspect_vsdx, slim_vsdx
from visio_slim.shortcut import (
    install_start_menu_shortcut,
    uninstall_start_menu_shortcut,
)


def _cmd_inspect(args: argparse.Namespace) -> int:
    report = inspect_vsdx(args.file)
    if args.json:
        payload = {
            "source_path": report.source_path,
            "disk_bytes": report.disk_bytes,
            "uncompressed_bytes": report.uncompressed_bytes,
            "elapsed_seconds": round(report.elapsed_seconds, 3),
            "masters_total": len(report.masters),
            "removable_ordinary_masters": len(report.removable_ordinary_masters),
            "removable_pattern_masters": len(report.removable_pattern_masters),
            "media_total": len(report.media),
            "orphaned_media": len(report.orphaned_media),
            "convertible_bmps": len(report.convertible_bmps),
            "large_emfs": len(report.large_emfs),
            "pages_total": len(report.pages),
            "total_polyline_vertices": report.total_polyline_vertices,
            "insights": [
                {"severity": i.severity, "category": i.category, "title": i.title, "detail": i.detail}
                for i in report.insights
            ],
            "warnings": list(report.warnings),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"VisioSlim 体检报告: {report.filename}")
    print(
        f"  磁盘体积: {format_bytes(report.disk_bytes)} | "
        f"解压体积: {format_bytes(report.uncompressed_bytes)} | "
        f"耗时: {report.elapsed_seconds:.2f}s"
    )
    print(
        f"  母版总数: {len(report.masters):,} "
        f"(可清理普通母版 {len(report.removable_ordinary_masters):,}, "
        f"可清理自定义图案 {len(report.removable_pattern_masters):,}, "
        f"解压减负 {format_bytes(report.removable_masters_uncompressed_bytes)})"
    )
    print(
        f"  媒体总数: {len(report.media):,} "
        f"(孤立 {len(report.orphaned_media)}, "
        f"可无损转PNG的BMP {len(report.convertible_bmps)}, "
        f"巨型EMF预警 {len(report.large_emfs)})"
    )
    print(
        f"  页面总数: {len(report.pages)} | "
        f"POLYLINE 顶点总计: {report.total_polyline_vertices:,}"
    )

    if report.insights:
        print("\n根因洞察:")
        for item in report.insights:
            print(f"  [{item.severity.upper()}] {item.title}")
            print(f"      {item.detail}")

    if report.warnings:
        print("\n保守保护告警:")
        for w in report.warnings:
            print(f"  - {w}")

    return 0


def _cmd_slim(args: argparse.Namespace) -> int:
    base = SlimOptions.deep() if args.deep else SlimOptions.basic()
    options = SlimOptions(
        remove_unused_ordinary_masters=base.remove_unused_ordinary_masters and not args.keep_ordinary_masters,
        remove_unused_pattern_masters=base.remove_unused_pattern_masters and not args.keep_patterns,
        remove_orphaned_media=base.remove_orphaned_media and not args.keep_orphaned_media,
        convert_bmp_to_png=base.convert_bmp_to_png and not args.keep_bmp,
        optimize_png_lossless=base.optimize_png_lossless,
        downsample_images=base.downsample_images,
        max_image_dimension=base.max_image_dimension,
        jpeg_quality=base.jpeg_quality,
        simplify_polylines=base.simplify_polylines,
        polyline_tolerance=base.polyline_tolerance,
        recompress_zip_max=base.recompress_zip_max,
    )
    result = slim_vsdx(
        source_path=args.file,
        output_path=args.output,
        options=options,
        force_overwrite=args.force_overwrite,
    )
    disk_pct = result.disk_saved_ratio * 100
    uncomp_pct = result.uncompressed_saved_ratio * 100
    print(f"瘦身完成: {result.output_path}")
    print(
        f"  磁盘体积: {format_bytes(result.before_disk_bytes)} -> {format_bytes(result.after_disk_bytes)} "
        f"({'-' if disk_pct >= 0 else '+'}{abs(disk_pct):.1f}%)"
    )
    print(
        f"  解压体积: {format_bytes(result.before_uncompressed_bytes)} -> {format_bytes(result.after_uncompressed_bytes)} "
        f"({'-' if uncomp_pct >= 0 else '+'}{abs(uncomp_pct):.1f}%)"
    )
    print(
        f"  母版清理: 普通 {result.removed_ordinary_masters:,} + 图案 {result.removed_pattern_masters:,} "
        f"(剩余 {result.after_masters_count:,})"
    )
    extra_media = f" + 图片重压/降采样 {result.optimized_image_count}" if result.optimized_image_count else ""
    print(
        f"  媒体优化: 孤立清理 {result.removed_orphaned_media} + BMP转PNG {result.converted_bmp_count}{extra_media}"
    )
    if result.simplified_polyline_vertices:
        print(f"  折线简化: 移除 {result.simplified_polyline_vertices:,} 个冗余顶点")
    print(f"  OPC 自检: {'PASS' if result.validation.passed else 'FAIL'} | 耗时: {result.elapsed_seconds:.2f}s")

    if result.skipped_items:
        print("\n保守跳过项:")
        for s in result.skipped_items:
            print(f"  - {s}")
    return 0


def _cmd_install_shortcut(args: argparse.Namespace) -> int:
    created = install_start_menu_shortcut(desktop=args.desktop)
    for path in created:
        print(f"已创建快捷方式: {path}")
    return 0


def _cmd_uninstall_shortcut(_args: argparse.Namespace) -> int:
    removed = uninstall_start_menu_shortcut()
    if not removed:
        print("未找到已注册的 VisioSlim 快捷方式。")
    else:
        for path in removed:
            print(f"已移除快捷方式: {path}")
    return 0


def _cmd_gui(args: argparse.Namespace) -> int:
    from visio_slim.ui.app import main as gui_main

    gui_argv = [args.file] if args.file else []
    return gui_main(gui_argv)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="visio-slim",
        description="VisioSlim: Microsoft Visio (.vsdx) 体检诊断与无损瘦身工具",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="只读体检 .vsdx 文件")
    p_inspect.add_argument("file", type=Path, help="源 .vsdx 文件路径")
    p_inspect.add_argument("--json", action="store_true", help="输出 JSON 格式报告")
    p_inspect.set_defaults(func=_cmd_inspect)

    p_slim = sub.add_parser("slim", help="生成无损瘦身副本（默认不修改源文件）")
    p_slim.add_argument("file", type=Path, help="源 .vsdx 文件路径")
    p_slim.add_argument("-o", "--output", type=Path, default=None, help="输出 .vsdx 路径（默认同目录 _slim.vsdx）")
    p_slim.add_argument("--deep", action="store_true", help="启用深度清理（大图降采样、重压图片、简化超密折线与最大 ZIP 压缩）")
    p_slim.add_argument("--keep-ordinary-masters", action="store_true", help="保留未使用的普通母版")
    p_slim.add_argument("--keep-patterns", action="store_true", help="保留零引用的自定义图案母版")
    p_slim.add_argument("--keep-orphaned-media", action="store_true", help="保留孤立媒体文件")
    p_slim.add_argument("--keep-bmp", action="store_true", help="跳过 BMP 无损转 PNG")
    p_slim.add_argument("--force-overwrite", action="store_true", help="显式允许覆盖与源文件相同的路径")
    p_slim.set_defaults(func=_cmd_slim)

    p_inst = sub.add_parser("install-shortcut", help="注册 Windows 开始菜单无黑框快捷方式")
    p_inst.add_argument("--desktop", action="store_true", help="同时创建桌面快捷方式")
    p_inst.set_defaults(func=_cmd_install_shortcut)

    p_uninst = sub.add_parser("uninstall-shortcut", help="卸载 Windows 开始菜单与桌面快捷方式")
    p_uninst.set_defaults(func=_cmd_uninstall_shortcut)

    p_gui = sub.add_parser("gui", help="启动 PyQt5 现代桌面界面")
    p_gui.add_argument("file", nargs="?", default=None, help="可选：启动后自动体检的 .vsdx 文件")
    p_gui.set_defaults(func=_cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:  # noqa: BLE001
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
