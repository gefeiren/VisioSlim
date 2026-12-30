# VisioSlim 使用指南

VisioSlim 用于检查 Microsoft Visio（`.vsdx`）文件的体积构成，并在不安装 Visio 的情况下执行无损清理。本文档覆盖 Windows 便携版、桌面界面、命令行参考、常见问题及本地构建方法。

## 1. 适用场景与处理边界

### 自动执行的无损清理（默认开启，可逐项关闭）

- **未用普通母版**：清理页面、背景页、`document.xml` 及嵌套母版均未引用的普通主控形状（`MasterType` 属于常规用户母版范围），并连带删除其伴生 `.rels` 文件。
- **未用自定义图案母版**：清理零引用的自定义填充/线条/阴影图案母版（`PatternFlags != 0`）。此类母版通常不会被 Visio 自带的“减小文件大小”功能识别。
- **孤立图片**：清理 `visio/media/` 下不被任何 `.rels` 引用的残留媒体文件（含删除未用母版后新释放的媒体）。
- **外置 `.bmp` 无损转 `.png`**：仅当某 `.bmp` 的全部引用均为外置位图（`ForeignType="Bitmap"` + `<Rel>`）、色彩模式受支持（`1` / `L` / `P` / `RGB` / `RGBA`）且转码后 PNG 字节数严格小于原 BMP 时才执行替换，同时同步更新 `.rels`、`[Content_Types].xml` 和 `<ForeignData CompressionType="PNG">`。

### 可选的深度清理（`--deep` 或界面「深度清理」按钮）

- **位图降采样与重压**：在保留原始图片类型或将纯外置 `.tif`/`.tiff` 转为 `.png` 的前提下，将超长边位图缩放至不超过 1600 px（Lanczos），PNG 采用最高压缩级别重压，JPEG 采用质量 82 重编码；严格仅在结果字节数小于原图时替换。
- **超密 `POLYLINE` 折线抽稀**：对单条含 300 个以上纯数值顶点的 `POLYLINE` 公式执行迭代式 Douglas-Peucker 简化（默认容差 `0.002`），自动保护闭合回路并跳过含非数值子表达式的公式。
- **最高级别 ZIP 重打包**：以 deflate level 9 重新压缩输出 `.vsdx`。

### 仅诊断报告、不自动修改的内容

- **巨型 `.emf` / `.wmf` 图元文件**（解压体积 >= 10 MB）：在报告中标注文件名、体积与所在页面，供回 Visio 手动替换或处理。
- **高顶点数 `POLYLINE` 折线（初级模式下）**：初级无损模式仅列出页名、顶点数及热点 Shape ID，不改动几何；需要压缩折线体积时可改用深度清理模式。
- **OLE 内嵌对象与内联 Base64 数据**：凡涉及 `ForeignType="Object"` 或非标准外置位图引用的资源一律原样保留。
- **系统保留母版**：如动态连接线（`MasterType="541"`）、主题/数据图形等非普通母版类型一律保留。

### 写入与校验机制

- 源文件全程以只读方式打开，默认输出到同目录 `<原文件名>_slim.vsdx`（若目标文件已存在，依次顺延为 `_slim_2.vsdx`、`_slim_3.vsdx`）。
- 瘦身过程先写入目标目录下的临时文件，执行 8 项 OPC / XML 完整性校验（含 ZIP 路径规范、XML 良构性、关系目标与伴生 `.rels` 宿主对齐、`[Content_Types].xml` 覆盖、母版三方一致及转换后 PNG 的 `<ForeignData>` 协议校验），全部通过后才原子重命名为最终文件；任何环节失败或取消都会自动删除临时文件。

---

## 2. 方式一：Windows 便携版 ZIP（免安装 Python）

适用于不想配置 Python 环境的 Windows 用户。从 Releases 下载（或自行构建）`VisioSlim-v0.2.0-win64-portable.zip`，将压缩包内的 `VisioSlim/` 文件夹完整解压到任意目录。

解压后的目录结构：

```text
VisioSlim/
├── VisioSlim.exe                 # 主程序（无控制台黑框）
├── 创建开始菜单快捷方式.bat       # 在当前用户开始菜单注册快捷方式
├── 移除开始菜单快捷方式.bat       # 移除开始菜单及桌面快捷方式
├── 使用说明.txt                   # 简明说明
├── assets/
│   └── visio_slim.ico            # 应用图标
└── _internal/                    # PyInstaller 运行时依赖目录（请勿删除）
```

常用操作：

- **启动程序**：双击 `VisioSlim.exe`；也可以将 `.vsdx` 文件直接拖到 `VisioSlim.exe` 图标上启动并自动分析。
- **注册开始菜单快捷方式**：双击运行 `创建开始菜单快捷方式.bat`（无需管理员权限）。如需同时创建桌面快捷方式，可在命令行运行：
  ```bat
  VisioSlim.exe --install-shortcut-desktop
  ```
- **移除快捷方式与卸载**：先双击 `移除开始菜单快捷方式.bat`（或运行 `VisioSlim.exe --uninstall-shortcut`），然后直接删除整个 `VisioSlim/` 文件夹即可。

---

## 3. 方式二：源码运行与桌面界面操作

### 环境要求与安装

- Python >= 3.11
- 核心依赖：`lxml>=5.0`、`Pillow>=10.0`
- 桌面界面依赖：`PyQt5>=5.15`

在项目根目录安装：

```bash
pip install -e .[gui]
```

启动桌面界面（任选其一）：

```bash
pythonw launch_visioslim.pyw
# 或
visio-slim-gui
# 或通过 CLI 启动并直接打开指定文件
visio-slim gui path/to/diagram.vsdx
```

### 界面各区域说明

1. **顶部栏与拖放区**：
   - 将 `.vsdx` 文件拖入窗口，或点击「打开文件」选择文件；空态下保留最近打开的 5 条记录。
   - 顶部栏提供「重新扫描」与「添加到开始菜单」按钮。
2. **顶部 4 项指标卡**：
   - **文件体积**：同时显示磁盘体积与解压体积。**解压体积**直接决定 Visio 打开文档时的解析耗时与内存占用（精确统计）；**磁盘体积**受 ZIP 压缩率影响，因此“预计可释放”中的磁盘体积为保守区间估算。
   - **未用母版与图案**：汇总可安全回收的普通母版与自定义图案数量及解压体积。
   - **图片与大图**：汇总孤立图片、可转 PNG 的 BMP 数量以及巨型 EMF 告警数。
   - **预计可释放**：根据右侧当前勾选的清理项实时重算。
3. **体积构成条**：
   - 按媒体、母版、页面、其他四类展示包内解压体积占比，鼠标悬停可查看精确字节数与比例。
4. **4 个诊断标签页**：
   - **概览**：按影响程度展示主要问题卡片（点击卡片可直接跳转到对应明细标签页并应用筛选）以及包内大对象排行。
   - **母版与图案** / **图片** / **页面**：支持关键字搜索、状态筛选与列排序。在表格行上**右键可复制定位信息**（页名、Shape ID 或媒体文件名），便于回到 Visio 中定位巨型 EMF 或超密折线。
5. **右侧清理选项与输出路径**：
   - 4 项无损清理默认全选，取消勾选会实时更新预计释放体积；若文档含巨型 EMF 或超密折线，右侧会显示只读提示。
   - 确认「另存为」路径后可选择「初级清理」（无损，不改变画质）或「深度清理」（大图限 1600 px / JPEG 82 / TIFF 转 PNG / 折线抽稀 / ZIP 最高压缩）。完成后顶部显示前后体积对比与校验状态，可直接点击打开输出目录或调用系统默认程序（Visio）打开验证。

---

## 4. 方式三：命令行（CLI）参考

安装后可使用 `visio-slim` 命令。命令正常执行返回退出码 `0`；参数错误、文件不存在、路径冲突或校验未通过时，错误信息输出到 `stderr` 并返回 `1`。

### `visio-slim inspect`

只读检查 `.vsdx` 文件的体积构成、冗余母版、媒体资源与页面折线热点。

```bash
visio-slim inspect <file> [--json]
```

| 参数 | 说明 |
| :--- | :--- |
| `file` | 源 `.vsdx` 文件路径（必填） |
| `--json` | 以 JSON 格式输出结构化诊断结果，便于脚本解析 |

示例：

```bash
visio-slim inspect diagram.vsdx
visio-slim inspect diagram.vsdx --json > report.json
```

### `visio-slim slim`

执行无损瘦身并另存为新文件（默认不修改源文件）。

```bash
visio-slim slim <file> [-o OUTPUT] [--keep-ordinary-masters] [--keep-patterns] \
                [--keep-orphaned-media] [--keep-bmp] [--force-overwrite]
```

| 参数 | 说明 |
| :--- | :--- |
| `file` | 源 `.vsdx` 文件路径（必填） |
| `-o`, `--output` | 输出 `.vsdx` 路径；省略时默认输出同目录 `<原文件名>_slim.vsdx` |
| `--deep` | 启用深度清理（大图降采样、重压图片、TIFF 转 PNG、简化超密折线与最大 ZIP 压缩） |
| `--keep-ordinary-masters` | 保留未使用的普通母版 |
| `--keep-patterns` | 保留零引用的自定义图案母版 |
| `--keep-orphaned-media` | 保留孤立媒体文件 |
| `--keep-bmp` | 跳过 `.bmp` 无损转 `.png` |
| `--force-overwrite` | 显式允许输出路径与源文件路径相同（默认禁止覆盖原文件） |

示例：

```bash
# 使用默认初级无损清理，输出 diagram_slim.vsdx
visio-slim slim diagram.vsdx

# 启用深度清理（含大图降采样与超密折线抽稀）
visio-slim slim diagram.vsdx --deep

# 指定输出路径，且跳过 BMP 转 PNG
visio-slim slim path/to/diagram.vsdx -o path/to/output.vsdx --keep-bmp
```

### `visio-slim gui`

启动 PyQt5 桌面界面，可选传入一个 `.vsdx` 文件路径在启动后自动分析。

```bash
visio-slim gui [file]
```

### `visio-slim install-shortcut` / `visio-slim uninstall-shortcut`

在 Windows 下注册或卸载当前用户的开始菜单无黑框快捷方式（写入 `%APPDATA%\Microsoft\Windows\Start Menu\Programs\VisioSlim.lnk`）。

```bash
visio-slim install-shortcut [--desktop]
visio-slim uninstall-shortcut
```

| 参数 | 说明 |
| :--- | :--- |
| `--desktop` | 仅用于 `install-shortcut`，同时在当前用户桌面创建快捷方式 |

---

## 5. 常见问题（FAQ）与排障

### 为什么 Visio 自带的“减小文件大小”显示 0 个未用母版，VisioSlim 却扫出成百上千个？

Visio 自带的清理窗口主要统计普通文档模具中的未使用主控形状，且在编辑会话内可能受撤销栈占用影响；而通过复制粘贴、导入 CAD / 第三方图形或旧版模板积累下来的自定义图案母版（`PatternFlags != 0`）通常不会出现在该统计中。VisioSlim 会扫描全包页面、样式表和嵌套母版引用，专门识别并回收这类零引用图案母版。

### 提示文件被占用、拒绝访问或无法写入怎么办？

常见原因包括：源文件或目标文件正在 Visio 中打开、文件位于 OneDrive / 网盘同步目录并正被同步进程锁定、或输出目录无写入权限。请关闭 Visio 中对应的文档，或等待同步完成后点击「重试」，也可以在界面中更换输出路径后重新执行。

### 为什么某些 `.bmp` 文件显示为“BMP (跳过)”而没有转成 PNG？

VisioSlim 仅在确认安全且确实能减小体积时才转换 `.bmp`。以下情况会自动跳过并保留原图：
- 该图片被 OLE 嵌入对象（`ForeignType="Object"`）或其他非外置位图方式引用；
- 图片色彩模式不在无损支持范围（`1` / `L` / `P` / `RGB` / `RGBA`）内，或图像数据损坏无法读取；
- 无损转为 PNG 后文件字节数未小于原 BMP。

### 报告或日志中出现“保守保留：……无明确公式，已跳过自定义图案清理”是什么意思？

Visio 中自定义填充、线条、阴影和箭头图案通常通过 `USE("图案名")` 公式引用。如果某个形状单元格直接写入了超出内置编号范围的缓存数值，但缺少可解析的 `USE(...)` 公式，静态解析无法 100% 确定该数值对应哪一个自定义图案母版。此时 VisioSlim 会触发保守保护机制，跳过对应类别的自定义图案清理，避免误删仍在使用的图案。

### 瘦身后如何在 Visio 中确认文件正常？

1. 不要立即删除源文件，先用 Microsoft Visio 打开生成的 `*_slim.vsdx`。
2. 观察打开过程是否出现文件修复弹窗，并抽查关键页面上的图形、填充图案与图片显示是否与原文件一致。
3. 确认无误后，再决定归档或替换原文件。

---

## 6. 开发者构建与测试

安装开发与打包依赖：

```bash
pip install -e .[gui,dev,build]
```

运行单元测试：

```bash
pytest -q
```

构建 Windows 便携版 ZIP（调用 PyInstaller `--onedir --windowed`，自动排除无关重型模块，并打包快捷方式脚本与图标）：

```bash
python scripts/build_release.py
```

构建完成后，产物位于 `dist/VisioSlim-v0.2.0-win64-portable.zip`，终端会打印压缩包大小与 SHA-256 校验值。
