# TODO 与开发路线图

本文档记录 VisioSlim 已实现的功能范围、开源发布检查项以及后续版本的规划。

## 已完成（v0.2.0）

- [x] **初级清理 / 深度清理双模式**：界面与 CLI（`--deep`）支持区分无损初级清理与深度清理模式。
- [x] **`POLYLINE` 超密折线抽稀**：新增迭代式 Douglas-Peucker 简化引擎（支持 20 万+ 顶点防栈溢出、自动保护闭合回路并跳过含非数值公式的单元格）。
- [x] **位图降采样与深度压缩**：深度模式下支持超大 PNG/JPEG/BMP 限边 1600 px 降采样、PNG level 9 重压、JPEG 82 重编码、TIFF 转 PNG 及 ZIP level 9 最大压缩。
- [x] **高分屏排版与 UI 优化**：统一切换 `pt` 相对字号并加宽右侧面板、增大控件点击区与表格行高，进一步精简提示文案。

## 已完成（v0.1.0）

- [x] **只读体积诊断**：统计 `.vsdx` 磁盘体积与解压体积分解（媒体 / 母版 / 页面 / 其他），识别未用普通母版、未用自定义图案母版、孤立媒体、可无损转换的 `.bmp`、巨型 `.emf` 及高顶点数 `POLYLINE` 折线，支持定位到页名与 Shape ID。
- [x] **保守可达性引用图回收**：以全部页面、背景页、`visio/document.xml`（含 `DocumentSheet` 与 `<StyleSheet>`）为根，沿母版依赖关系做传递闭包扫描，全量解析公式中的 `USE(...)`（匹配 `Name` 与 `NameU`）；同步清理已删母版的伴生 `.rels` 文件；对系统母版类型实施白名单保护，对缺少明确公式的高数值图案单元格触发保守保护，避免误删。
- [x] **媒体无损优化**：清理未被引用的孤立媒体；对纯外置位图引用的 `.bmp` 执行无损转 `.png`（仅在体积严格变小时替换），并原子同步 `.rels`、`[Content_Types].xml` 与 `<ForeignData CompressionType="PNG">`。
- [x] **OPC 一致性校验与原子写入**：写出前执行 8 项 OPC / XML 完整性检查，先写入同目录临时文件并通过校验后再原子替换；默认输出 `<原文件名>_slim.vsdx`，不覆盖源文件。
- [x] **PyQt5 桌面界面**：支持拖放加载、4 项体积指标、体积构成条、4 个诊断标签页（虚拟化表格承载数千行母版）、右键复制定位信息与独立清理开关。
- [x] **命令行接口（CLI）**：提供 `visio-slim inspect`（含 `--json`）、`slim`、`gui`、`install-shortcut`、`uninstall-shortcut`。
- [x] **Windows 快捷方式与图标**：内置多尺寸 `.ico` 图标生成与当前用户开始菜单无黑框快捷方式注册，兼容源码运行与 PyInstaller 打包态。
- [x] **便携版构建与自动化测试**：提供 `scripts/build_release.py` 生成 Windows 便携版 ZIP 包及 SHA-256 校验值；包含 20 项核心与打包单元测试。
- [x] **开源许可与文档整理**：配置 MIT License、补充商用与免责说明、完善 `README.md` / `docs/USAGE.md` / `docs/SPEC.md`。

## 后续发布完善（Release Prep）

- [ ] 补充脱敏后的桌面界面截图（使用合成示例文件）并关联到 `README.md`。
- [ ] 配置 GitHub Actions CI 工作流，在 push 与 Pull Request 时自动运行 `pytest -q`。
- [ ] 配置 GitHub Actions Release 工作流，在推送版本 Tag 时自动运行 `scripts/build_release.py` 构建 Windows 便携版 ZIP 并附带 SHA-256 发布到 GitHub Releases。
- [ ] 添加 `CHANGELOG.md`，记录各版本变更内容。

## 下一阶段核心功能（v0.3.x）

- [ ] **多文件批量处理**：命令行新增 `visio-slim batch` 子命令，桌面端增加批处理队列视图与汇总统计。
- [ ] **自定义深度清理参数**：在界面与 CLI 暴露可调的最大边长（px）、目标 DPI、JPEG 质量与 `POLYLINE` 物理容差（pt/mm）配置项。
- [ ] **静态单文件 HTML 诊断报告导出**：支持将诊断结果导出为不依赖外部资源的单文件 HTML，便于存档或分享排查。

## 长期探索与兼容性增强（Backlog）

- [ ] **巨型 EMF / WMF 内部记录流解析**：区分“外层封装大尺寸 DIB 位图”与“纯矢量超密路径”，并评估可选栅格化或位图提取方案。
- [ ] **样式表与未用主题 / 数据图形精简**：在保证继承链完整的前提下，研究对未引用 `<StyleSheet>`、主题及数据图形的保守清理。
- [ ] **`.vsdm`（含宏文档）支持边界研究**：实现只读诊断，并评估在不破坏 VBA 工程部件（`vbaProject.bin`）前提下的安全写回条件。
- [ ] **跨版本 Visio 回归样本库**：收集并构建覆盖 Microsoft Visio 2013 / 2016 / 2019 / 2021 / 365 的脱敏回归测试样本集。
- [ ] **Windows Visio COM 自动化对比校验脚本**：供开发者本地回归测试使用，自动调用本机 Visio 打开优化前后文件并比对渲染与告警状态（不引入运行期依赖）。
