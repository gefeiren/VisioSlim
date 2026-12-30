# VisioSlim

Microsoft Visio（`.vsdx`）文件体积诊断与无损清理工具。无需安装 Visio，直接解析 `.vsdx`（OPC / ZIP）包内 XML 与媒体资源，另存为精简副本。

仓库地址：https://github.com/gefeiren/VisioSlim

## 背景

长期编辑或多次复制粘贴后的 `.vsdx` 文件常出现体积膨胀、打开缓慢与内存占用过高的问题。除普通未用母版外，自定义图案母版（`PatternFlags != 0`）、孤立媒体与未压缩 `.bmp` 位图往往无法通过 Visio 自带的“减小文件大小”功能彻底清理。VisioSlim 在不修改源文件的前提下，完成体积构成分析与保守无损回收。

## 功能与边界

**初级清理（默认，无损，可逐项开关）：**
- 清理零引用的普通母版与自定义图案母版（扫描页面、背景页、`document.xml`、`<StyleSheet>` 及嵌套母版传递闭包，保留系统母版，对缺少 `USE(...)` 公式的高数值图案触发保守保护）。
- 清理 `visio/media/` 中未被引用的孤立媒体文件。
- 将纯外置位图引用的 `.bmp` 无损转为 `.png`（仅在体积严格变小时替换，并同步更新 `.rels`、`[Content_Types].xml` 与 `<ForeignData CompressionType="PNG">`）。
- 写入前执行 8 项 OPC / XML 完整性校验，通过临时文件原子写出，默认输出 `<原文件名>_slim.vsdx`，不覆盖源文件。

**深度清理（可选，`--deep` 或界面“深度清理”按钮）：**
- 在初级清理基础上，对超大位图执行降采样与重压（长边限 1600 px、JPEG 质量 82、PNG 最高级重压、TIFF 转 PNG，严格仅在体积变小时替换）。
- 对单条 >= 300 顶点的纯数值 `POLYLINE` 折线执行迭代式 Douglas-Peucker 抽稀（默认容差 `0.002`，保护闭合回路与非数值子表达式）。
- 使用 ZIP 最高压缩级别（level 9）重新打包。

**仅诊断定位、不自动修改：**
- 巨型 `.emf` / `.wmf` 图元文件（>= 10 MB 解压体积）在界面与报告中给出页名和文件名供回 Visio 手动处理。
- OLE 内嵌对象与内联 Base64 资源原样保留。

## 快速开始

### Windows 便携版（免安装 Python）

在 [Releases](https://github.com/gefeiren/VisioSlim/releases) 下载并解压 `VisioSlim-v0.2.0-win64-portable.zip` 到任意目录，双击 `VisioSlim.exe` 启动桌面界面。如需在开始菜单检索启动，可运行目录内的 `创建开始菜单快捷方式.bat`。

### 源码与命令行

需要 Python >= 3.11：

```bash
git clone https://github.com/gefeiren/VisioSlim.git
cd VisioSlim
pip install -e .[gui]

# 启动桌面界面
pythonw launch_visioslim.pyw

# 命令行只读诊断与瘦身（默认初级无损，可加 --deep 启用深度清理）
visio-slim inspect path/to/diagram.vsdx
visio-slim slim path/to/diagram.vsdx
visio-slim slim path/to/diagram.vsdx --deep
```

## 文档

- [使用指南（docs/USAGE.md）](docs/USAGE.md)：便携版说明、桌面界面操作、CLI 完整参数与常见问题
- [开发计划（TODO.md）](TODO.md)：已完成功能、发布准备与后续路线图
- [技术架构与协议说明（docs/SPEC.md）](docs/SPEC.md)：包结构规则、引用图算法、位图同步与校验设计

## 本地测试与构建

```bash
pip install -e .[gui,dev,build]

# 运行单元测试
pytest -q

# 构建 Windows 便携版 ZIP（产物位于 dist/VisioSlim-v0.2.0-win64-portable.zip）
python scripts/build_release.py
```

## 许可证与商用说明

本项目基于 [MIT License](LICENSE) 开源：

- **允许个人与商业使用**：可免费用于个人、科研及商业环境，允许自由修改、二次分发、内部集成或重新打包，无需额外授权费。
- **使用条件**：二次分发源码或二进制产物时，需保留原始版权声明与 [LICENSE](LICENSE) 许可文件。
- **免责与商标声明**：本软件按“现状（AS IS）”提供，不附带任何明示或默示担保，建议在 Visio 中打开确认瘦身副本无误后再归档或替换原文件。本项目为独立开源工具，与 Microsoft Corporation 或 Microsoft Visio 无隶属、赞助或官方背书关系。
