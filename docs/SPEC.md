# VisioSlim 技术架构与协议说明

本文档说明 VisioSlim 的模块划分、`.vsdx`（OPC / XML）解析与回收规则、媒体无损转码协议同步及完整性校验设计。

---

## 1. `.vsdx` 常见体积膨胀成因与处理边界

| 膨胀类型 | 典型成因 | 默认处理策略 |
| :--- | :--- | :--- |
| **自定义图案母版**（`PatternFlags != 0`） | 外部矢量图（PDF / SVG / CAD / 科学绘图）导入后残留的填充、线条或箭头图案母版，常规文档模具清理无法识别 | **无损回收**：全包引用图可达性 GC |
| **普通未用主控形状**（`PatternFlags = 0`） | 删除旧页面或形状后残留在 `visio/masters/` 中的历史母版 | **无损回收**：纳入同一 GC 引擎 |
| **孤立媒体与未压缩 `.bmp`** | 删除页面/母版后悬空的媒体文件，以及剪贴板粘贴产生的未压缩位图 | **无损处理**：清理孤立媒体；纯外置 `.bmp` 无损转 `.png` 并同步元数据 |
| **巨型 `.emf` 与超密 `POLYLINE` 折线** | 复杂矢量图元流或高采样率曲线单属性内联数万个顶点 | **只读诊断定位**：标注所在页名、文件名与 Shape ID，不自动修改 |

---

## 2. 系统分层架构

```text
VisioSlim/
├── launch_visioslim.pyw           # Windows 无控制台 GUI 启动入口
├── scripts/
│   └── build_release.py           # PyInstaller Windows 便携版 ZIP 构建脚本
├── src/visio_slim/
│   ├── core/                      # 纯文件级诊断与优化核心（无 GUI / COM 依赖）
│   │   ├── models.py              # 不可变诊断报告、优化选项与结果数据模型
│   │   ├── opc.py                 # OPC/ZIP 读写、POSIX 路径规范化、.rels 与 Content_Types 维护
│   │   ├── inspector.py           # 只读流式体检（体积构成、母版/图案、媒体、页面与折线热点）
│   │   ├── reference_graph.py     # 全包引用图传递闭包 GC 与数值阈值保守熔断
│   │   ├── media_optimizer.py     # 孤立媒体清理与全包原子联动 BMP→PNG 无损转码
│   │   ├── validator.py           # OPC 8 项一致性强校验守门人
│   │   └── pipeline.py            # 协作式取消、进度回调与原子写出 `<stem>_slim.vsdx`
│   ├── ui/                        # PyQt5 桌面表现层（后台线程执行全部耗时任务）
│   │   ├── app.py                 # 高分屏 DPI、微软雅黑全局字体与便携态快捷方式参数入口
│   │   ├── styles.py              # 浅色工程风设计 Token 与集中式 QSS
│   │   ├── workers.py             # QThread 后台体检与瘦身 Worker
│   │   ├── widgets.py             # 自绘体积构成条、表格状态徽章代理、洞察卡片与告警横幅
│   │   ├── table_models.py        # 虚拟化表格模型与排序筛选代理
│   │   └── main_window.py         # 主窗口与交互状态流转
│   ├── shortcut.py                # 多尺寸 .ico 图标生成与 Windows 开始菜单快捷方式注册
│   └── cli.py                     # 命令行入口（inspect / slim / gui / install-shortcut）
└── tests/                         # 自动化合成 .vsdx 单元测试套件
```

### 分层与安全约束
- `core/` 不依赖任何界面框架或 Windows COM 接口，可独立用于 CLI、服务端脚本或自动化测试。
- 源文件始终只读打开；写出时先写入目标目录临时文件，通过 OPC 完整性自检后再原子重命名到目标路径，取消或异常时自动清理临时文件。

---

## 3. 核心协议与回收规则

### 3.1 母版与自定义图案保守可达性 GC
1. **GC 根集合**：全部页面 XML、背景页以及 `visio/document.xml`（含 `DocumentSheet` 与全部 `<StyleSheet>`，防止样式继承漏判）。
2. **可回收母版类型白名单**：候选回收集限定为 `MasterType in ("", "1", "2")`（覆盖普通主控形状与自定义图案母版）；其余系统特殊母版（如动态连接线 `MasterType="541"`、主题与数据图形等）、`MasterShortcut` 目标以及在可达 XML 中命中 `UniqueID` / `BaseID` 的母版一律保守保留。
3. **全量公式扫描与传递闭包**：扫描所有可达 XML（含可达母版内部子形状）的任意单元格公式中的 `USE("...")`（支持条件嵌套、大小写不敏感与引号反转义），同时匹配 `Name` 与 `NameU`，沿母版依赖执行 BFS 传递闭包。
4. **数值阈值保守熔断**：若可达作用域内 5 类图案单元格（`FillPattern`、`ShdwPattern`、`LinePattern`、`BeginArrow`、`EndArrow`）存在超出内置范围的缓存数值且缺少可解析的 `USE(...)` 公式，则自动保留自定义图案母版并输出提示，避免误删在用图案。
5. **伴生关系与空容器保持**：删除某 `master*.xml` 时连带清理其伴生 `_rels/master*.xml.rels`；即使全部普通母版被清空，也保留合法的空 `<Masters/>` 与 `<Relationships/>` 根结构。

### 3.2 外置 BMP → PNG 无损转换与四处原子联动
1. **反向索引门禁**：构建全包媒体反向索引，仅当指向该 `.bmp` 的全部引用均为外置位图（`<ForeignData ForeignType="Bitmap">` + `<Rel>`）、Pillow 可无损读写（`1`/`L`/`P`/`RGB`/`RGBA`）且 PNG 字节数严格小于原 BMP 时才执行替换；OLE 嵌入对象（`ForeignType="Object"`）、图元文件（`EnhMetaFile`）与内联 Base64 一律跳过。
2. **四处同步更新**：
   - 替换 ZIP 内媒体文件（`.bmp` → 无冲突 `.png`）；
   - 更新全包所有引用该媒体的 `.rels` 目标路径；
   - 在 `[Content_Types].xml` 中补齐 PNG 声明并同步可能存在的 `<Override>`；
   - 同步更新所有关联 `<ForeignData>` 为 `CompressionType="PNG"` 并移除冲突的 `CompressionLevel`。

### 3.3 OPC 8 项一致性校验
每次写出前执行 8 项强制校验：
1. ZIP 路径统一为 POSIX 正斜杠、无前导 `/`、无 `..` 且大小写规范后无重复条目；
2. 核心部件 `[Content_Types].xml` 与 `_rels/.rels` 存在；
3. `[Content_Types].xml` 的 `<Override>` 无悬空路径，且包内所有文件均具备匹配的 `<Default>` 或 `<Override>`；
4. 所有伴生 `.rels` 对应的宿主文件存在；
5. 每个 `.rels` 内 `Relationship/@Id` 唯一，且所有非外部 `Target` 指向包内有效文件；
6. 核心与已修改 XML 均可被加固解析器（禁用实体展开与网络访问、开启大文档树支持）严格解析；
7. `visio/masters/masters.xml`、`visio/masters/_rels/masters.xml.rels` 与包内 `master*.xml` 严格一一对应；
8. 本次转换生成的外部 PNG 对应的 `<ForeignData ForeignType="Bitmap">` 具备 `CompressionType="PNG"`。

---

## 4. 桌面界面与便携打包设计

- **界面技术栈**：PyQt5 原生桌面应用，全局配置 `Microsoft YaHei UI` 抗锯齿字体与等宽数字列；数千行母版/媒体表格采用虚拟化 `QAbstractTableModel` + 轻量 `QStyledItemDelegate` 徽章绘制，避免主线程卡顿。
- **后台异步与异常恢复**：体检与瘦身任务均运行在独立 `QThread` 中，支持协作式取消；遇到文件被 Visio 或同步盘锁定时以可恢复内联横幅提示，支持重试或更换输出路径。
- **便携运行态与快捷方式**：`shortcut.py` 与 `ui/app.py` 兼容源码运行（`pythonw.exe` + `launch_visioslim.pyw`）与 PyInstaller 打包运行（直接指向 `VisioSlim.exe`），并通过独立命令行参数支持开始菜单快捷方式的静默注册与移除。
