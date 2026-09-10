# SuLang（速语言）IDE

这是一个以 AST 为核心、面向后续代码转换和模块扩展的速语言结构化 IDE 原型，编辑体验保持易语言的表格式编程风格。

## 环境

项目只使用本地虚拟环境，不向系统 Python 安装依赖：

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

当前验证环境为 Python 3.14.5 + PySide6 6.11.2。已有 `.venv` 时直接使用其中的解释器，不必重新创建或向系统安装依赖。

## 运行

```powershell
.\.venv\Scripts\python.exe app.py
```

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

如需无窗口测试：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 项目存储

保存 `项目.suproj` 时会生成：

```text
项目.suproj             # 项目清单：配置、代码文件路径、稳定 ID、符号摘要
src/*.su                # 代码文件：纯文本源码，打开/保存的权威内容
项目.su                 # 所有代码文件拼接的可选汇总源码
项目.suindex.sqlite     # SQLite 符号索引缓存，可删除后重建
```

`.e`、`.eproj` 和 `.eindex.sqlite` 仅作为旧版 EIDE 工程兼容格式读取；新建和保存默认使用 `.su`、`.suproj` 和 `.suindex.sqlite`。模块清单统一使用 `.sumod`。`.su` 内的函数、参数、变量和数据类型使用常规 C++ 声明语法，表格视图直接读写同一套 AST；旧 `.e` 文件仍兼容原有点号语法。
```

项目文件中的核心层级为：

```text
Program
└── Assembly[]
    ├── global_variables[]
    ├── type_definitions[]
    └── Subroutine[]
        ├── parameters[]
        ├── variables[]
        └── statements[]
```

所有模型节点都有稳定 `id`，后续代码转换、引用追踪、重命名和插件接口应使用 `id`，不要使用显示名称作为唯一标识。

## 编辑器读写接口

`state.document.ProjectDocument` 是 UI 和存储之间的唯一文档接口：

```python
from state.document import ProjectDocument

document = ProjectDocument.create_default()
source = document.read_source()
document.write_source(source)

subroutine = next(document.program.all_subroutines())
source = document.read_subroutine_source(subroutine.id)
document.write_subroutine_source(subroutine.id, source)
document.save("项目.suproj")
```

接口职责：

- `read_source()`：读取完整项目 `.su` 源码
- `write_source(source)`：解析并替换完整 AST
- `read_subroutine_source(id)`：读取单个子程序源码
- `write_subroutine_source(id, source)`：解析并更新单个子程序
- `save(path)`：校验后写入 `.suproj`、`.su` 和 SQLite 索引
- `validate()`：检查空名称、非法名称、重复名称和重复 ID
- `undo()` / `redo()`：统一 AST 快照撤销重做

界面以程序集为一个 `CodePage`，`read_source()` / `write_source(source)` 操作当前选中的子程序；写入成功后同步表格和源码，失败时抛出异常。源码视图使用 C++ 风格的 `namespace`、函数、参数、变量和 `struct/class` 声明，表格视图与源码视图共同维护同一套稳定 ID AST。旧版 `.e` 工程仍使用兼容解析器。

## 目录规范

```text
app.py                  # 兼容启动入口
ui/                     # Qt 界面层
    main_window.py      # 主窗口、菜单、停靠区及文档接口编排
    code_editor.py      # 源码输入、行号及语法高亮
    code_page.py        # 程序集页、成员导航、表格/源码切换与读写接口
    structured_editor.py # 同一滚动区内的程序集表、子程序块与正文
    table_models.py     # AST 快照映射到 QAbstractTableModel
    table_view.py       # 单元格委托、类型选择、行操作、TSV 剪贴板
    panels.py           # 工作夹、支持库参考、只读属性及输出
    solution_tree.py     # 解决方案树只读投影、分类、目录排序与稳定导航键
    icons.py             # 缓存的语义图标与高 DPI 渲染
    startup_page.py      # VS 风格启动页与最近项目入口
    theme.qss           # 统一深色主题
model/                  # AST、数据类型、模型校验
state/                  # 文档状态、统一提交、撤销重做
    document.py         # 项目文档、校验提交、批量源码提交、持久化
    structure_editor.py # 不依赖 Qt 的程序集/子程序结构编辑命令
    subroutine_editor.py # 旧模块导入兼容入口
storage/                # JSON、.e、SQLite、路径规范
converter/              # 源码 → AST → C++ 工程转换管线
compiler/               # C++ 生成、CMake、工具链连接器和工程导出
modules/                # C++ 支持库清单、发现和依赖解析
docs/                   # 架构和支持库开发文档
tests/                  # 核心契约及 Qt 界面回归测试
DESIGN.md               # 产品和技术设计基线
```

新增功能时建议遵循：

1. 先在 `model` 增加数据结构和稳定 ID。
2. 在 `state` 增加统一修改接口，所有修改走 `commit()`。
3. 在 `storage` 增加序列化或索引字段，并递增 schema 迁移版本。
4. 最后在 `ui/` 接入界面，`app.py` 仅保留兼容入口，不在控件中保存业务状态。
5. 为 AST 往返、保存加载和旧版本迁移添加测试。


## 界面整理（2026-09-08）

沿用 `DESIGN.md` 的四区布局和深色主题，保留项目文档、AST 与存储接口。

- 左侧：工作夹 / 支持库标签，支持程序结构筛选；程序树按“代码文件 → 程序集 → 子程序”展示参数、局部变量与类型成员。
- 中央：每个代码文件对应独立底部代码页 TAB，可拖动排序、关闭与重开；程序集 / 子程序下拉框使用真实节点 ID 跨文件导航，不生成示例节点。
- 右侧：选中节点的只读属性。未同步源码会显示提示；浏览属性和支持库不会修改代码。
- 底部：独立输出停靠区，保留八个标签，提供清空当前面板记录的操作。
- 查看菜单：分别切换工作夹、属性、输出，并可恢复默认布局。所有停靠面板都支持拖动、缩放、浮动与关闭。
- 状态栏：显示保存状态、光标行列、UTF-8 及当前 Python 主次版本。
- 无代码页时显示空白引导，不再强制重新打开最后关闭的标签。

### 工具栏、构建与调试

顶部使用两行固定的横向工具栏。第一行是主工具栏，第二行是独立调试工具栏；菜单与工具栏复用同一批 `QAction`，保持快捷键、启用状态和提示一致：

- 主工具栏从左到右为：新建/打开/保存/全部保存 → 撤销/重做/剪切/复制/粘贴 → 配置/平台 → 生成 C++/构建/重新构建/清理/检查/预演 → 项目环境/检测开发环境。
- 调试工具栏独立位于主工具栏下一行，从左到右为：启动调试/不调试运行 → 重启/停止 → 中断/单步跳过/单步执行/跳出函数 → 切换断点/删除所有断点。调试相关操作不再挤占构建和环境按钮所在的主工具栏。
- 构建、重新构建、清理、检查、预演开关、项目环境和检测开发环境均为独立按钮，单击直接执行，无下拉菜单。“新建”箭头保留代码文件、子程序和模块引用；“启动调试”保留下拉入口，同时“不调试运行”作为调试工具栏中的独立按钮显示。
- 源码导出等低频文件操作保留在菜单；剪切/复制/粘贴保留在主工具栏、编辑菜单及原有快捷键中。调用堆栈、监视、变量、错误列表和构建输出由底部标签切换，不在工具栏重复占位。调试运行状态显示在状态栏，不显示额外工作区标语。
- “视图 → 工具栏”提供“主工具栏”和“调试工具栏”两个显隐选项，恢复默认布局会同时恢复两行工具栏；最小窗口下仍保持横向排列，不产生第三条工具栏。
- 配置/平台下拉框按最长选项和当前字体自适应，不写死像素宽度、不随选中项反复伸缩；箭头区域与文字、图标分开，长配置名和弹出选项完整显示。
- 点击下拉框文字或箭头时，文字位置和基线保持不变；无论当前选择第几项，列表从控件底部展开，不按当前项反向上移覆盖控件。仅屏幕下方空间不足时保留 Qt 的屏幕边界处理。
- 项目环境对话框分为“构建配置”“运行与调试”“环境变量”三页，配置写入 `.eproj` 的 `Program.metadata["build_configuration"]`，不写入 `.e` 源码。
- 构建目录按 `build/<平台>/<配置>` 隔离；生成目录和构建目录经过项目边界校验；工作目录和可执行程序在启动前检查是否存在，允许使用项目外的工具，环境变量只覆盖子进程、不修改系统环境。
- `Ctrl+F7` 生成 C++，`Ctrl+Shift+B` 按当前模式构建，`Ctrl+Alt+F7` 检查项目，`F5` 使用当前配置直接启动调试，`Ctrl+F5` 启动已有程序，`Shift+F5` 停止运行或取消构建；构建、运行和调试过程及错误统一显示在底部日志。

当前调试边界保持真实：`Ctrl+F5` 是真实的异步不调试运行，支持参数、工作目录、项目环境、输出捕获、停止和重新启动；`F9` 断点和 `F10/F11/Shift+F11` 单步暂时禁用。调用堆栈、监视和局部变量标签可以打开，但在接入原生 C++ 调试器、源码映射和运行时协议前不提供运行时数据，不用 AST 静态数据冒充调试结果。

快捷键：

| 操作 | 快捷键 |
| --- | --- |
| 新建项目 | Ctrl+N |
| 新建代码文件 | Ctrl+Alt+N |
| 新建子程序 | Ctrl+Shift+N |
| 关闭代码页 | Ctrl+W |
| 下一个 / 上一个代码页 | Ctrl+Tab / Ctrl+Shift+Tab |
| 工作夹显隐 | Ctrl+B |
| 属性显隐 | Ctrl+Shift+F |
| 输出显隐 | Ctrl+` |
| 启动调试 | F5 |
| 检查项目 | Ctrl+Alt+F7 |
| 生成 C++ | Ctrl+F7 |
| 构建 | Ctrl+Shift+B |
| 开始执行（不调试） | Ctrl+F5 |
| 停止运行 / 取消构建 | Shift+F5 |

**当前边界**：已实现内嵌连续表格编辑、C++ 工程生成、CMake 构建编排、工具链检测、C/C++ 工程导出、支持库清单加载和异步不调试运行。属性面板仍只读；原生 C++ 调试适配器、源码映射和完整表达式编译诊断仍待后续接入。

兼容 `from app import MainWindow, CodePage, CodeEditor`，代码页仍使用 `read_source()` / `write_source()`。页面导航不触发源码重解析，未完成输入可保留在原标签；保存流程继续通过 `ProjectDocument`。

`tests/test_ui.py` 覆盖面板显隐、布局恢复、真实节点导航、代码文件 TAB 去重、新建代码文件、只读属性、草稿保留、关闭取消、JSON 保存后属性同步及小窗口布局。仅在无窗口 Qt 平台缺少字体时，测试进程会加载系统已有字体，不安装依赖、不修改系统字体。


## 代码区内嵌表格（2026-09-08）

按照示例图，**不是把声明放到独立属性页，而是在同一个代码编辑区内连续排列**：

```text
程序集声明表：窗口程序集名 / 保留 / 保留 / 备注
全局变量表（非空时）
子程序声明表：子程序名 / 返回值类型 / 公开 / 备注
参数表（非空时）：参数名 / 类型 / 参考 / 可空 / 数组 / 备注
局部变量表（非空时）：变量名 / 类型 / 静态 / 数组 / 备注
代码正文：普通文本输入、缩进、语法高亮
下一个子程序声明表……
```

- 一个代码文件对应一个底部 TAB；文件内按程序集连续显示声明和子程序。程序集 / 子程序下拉框可跨文件导航，目标文件会切换到已有 TAB，不会重复开页。
- 所有块共用外层滚动条。正文随行数增高，长行通过外层横向滚动访问，不在每个子程序中嵌套滚动框。
- 相邻声明表之间保留 6px 纵向留白（程序集/全局变量、子程序/参数/局部变量），避免边框贴合；隐藏空表不会留下额外间隔。
- 表格模式的正文行号在同一程序集页内连续编号，左侧行号与状态栏一致；正文空行计数，空子程序预留一行输入位置，声明表头和声明单元格不占正文行号。新增/删除/调整子程序及正文行数、撤销重做后自动更新，不修改 AST、节点 ID 或源码位置元数据。不同程序集分别从 1 开始；源码模式显示当前代码文件的完整 `.e` 文本，从文件首行开始编号。
- 单击文本或类型单元格即获得输入焦点，并按点击位置放置光标，不自动全选；可拖动选择、双击选词或 Ctrl+A 全选。保留 F2、Tab / Shift+Tab、Enter 提交和 Esc 放弃输入。
- 显示与编辑使用相同字体、文字起点和基线；进入编辑时文字不位移，长文本保持开头可见，不自动滚动到末尾。
- 声明表头不响应单击选中，不显示悬停、按下或选中高亮；单个单元格不绘制选中底色、焦点边框，文本编辑仍保留光标和文字选择，Ctrl / Shift 多选仍有范围提示。
- 表格四周统一为 1px 外框，网格只绘制内部行列分隔线；末行、末列及表头末列不与外框重复描边，编辑状态仍保留内部网格。
- 公开、参考、可空、数组、静态等布尔单元格默认留空，不画方形选择框；单击单元格任意位置切换居中小勾，空格键也可切换，支持撤销重做。
- 子程序不再包含“易包”选项或 `is_package` 字段（AST schema 4）；旧 JSON 字段及旧源码声明中的“易包”标志可读取并忽略，下次保存输出规范声明，不影响备注中的同名文本和项目模块引用。
- 类型列支持内置类型、自定义类型限定名称及可编辑的外部类型名。新参数和变量默认整数型；保留列只读。
- 页顶 `+ 子程序`、`+ 参数`、`+ 变量` 操作当前程序集/选中子程序；“更多”提供全局变量、删除/移动行和删除子程序。
- 在参数/变量表内使用 Insert / Enter 插入下一行、Ctrl+Delete 删除选中行、Alt+↑ / Alt+↓ 移动；支持右键菜单与 TSV 多行复制粘贴。
- 声明修改立即通过文档命令提交，正文在停止输入约 500ms 后提交；保存、模式切换、修改声明前也会提交正文。提交到文档不等于写入磁盘。
- Ctrl+Z / Ctrl+Y：未提交输入使用当前编辑器局部历史；已提交修改使用项目统一历史（上限 50 条）。插入/删除声明行、修改正文均可撤销。
- 无效名称、重复名称、错误类型或声明顺序会被拒绝。无效单元格不会关闭；切换失败时留在源码视图，显示错误并保留草稿。
- 一个代码文件对应一个源码编辑器和一个 TAB；源码修改会解析整个 `.e` 文件，再一次性替换该文件对应的 AST。解析失败时保留文本草稿，不破坏旧 AST，也不会覆盖磁盘源码。
- 表格修改提交后会重新序列化当前代码文件源码；源码和表格通过同步锁避免互相触发无限循环。
- 保存前提交当前仍在输入的单元格和源码草稿，校验后先原子写入各个 `.e` 文件，再写 `.eproj` 清单和 SQLite 索引；失败时不把界面标记为已保存。
- 关闭 TAB 仅关闭视图，不删除已提交的 AST。对尚未提交的输入会询问；“放弃”只丢弃草稿，已提交结构仍留在项目中。退出或替换项目时会询问保存整个项目。

### 结构化命令接口

```python
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor

document = ProjectDocument.create_default()
routine = next(document.program.all_subroutines())
commands = SubroutineEditor(document, routine.id)
parameter_id = commands.insert_row("parameters")
commands.update_field("parameters", parameter_id, "name", "标题")
commands.update_field("parameters", parameter_id, "type", "文本型")
commands.update_field("parameters", parameter_id, "is_nullable", True)
commands.replace_body("调试输出（标题）")
structure = commands.snapshot().to_dict()
source = commands.read_body()
```

- `snapshot()` 返回独立副本；表格通过稳定 ID 修改节点，不把持有的旧节点对象直接写回文档。
- `update_field(section, node_id, field, value)`、`insert_row(section, position)`、`delete_rows(section, ids)`、`move_row(section, id, direction)`、`paste_cells(section, row, column, matrix)` 都经过校验和统一历史。
- `SubroutineEditor` 的区域为 `declaration`、`parameters`、`variables`、`statements`；`read_body()` / `replace_body(text)` 操作正文。
- `AssemblyEditor(document, assembly_id)` 支持 `assembly`、`global_variables`、`add_subroutine()`、`delete_subroutine(id)`；程序集重命名同步已有自定义类型的限定名。
- `ProjectDocument.write_subroutine_sources({id: source, ...})` 保留用于结构化命令兼容；代码页源码使用 `read_code_file_source()` / `write_code_file_source()` 读写完整文件。
- `ProjectDocument.load()` 优先读取 `.eproj` 中的文件清单，再从每个相对路径 `.e` 文件解析 AST；旧版包含完整 `program` AST 的 `.eproj` 会自动兼容，并在下次保存时迁移为清单格式。
- `CodePage.current_editor()` / `MainWindow.current_editor()` 返回当前模式的文本控件；`CodePage.editor` 现在是当前代码文件的完整源码编辑器。

### 已验证与边界

测试覆盖连续布局、代码文件 TAB 去重、单元格键盘/鼠标、类型与布尔值、行增删移动、剪贴板原子性、空表显隐、无效草稿保护、稳定 ID、元数据、批量源码提交、保存加载、撤销重做、窄窗口与正文滚动。

本轮实现的是易语言风格的声明表与代码正文组合，不是完整易语言兼容 IDE：未实现语义化流程树、断点调试、自动补全、窗口设计器、编译运行或原生易语言二进制项目兼容。正文保留为带稳定 ID 的语句文本及粗粒度 `kind`；任意代码转换仍需后续语法/语义解析。

`.e` 是代码内容的权威纯文本文件，适合像 C++ 工程一样独立版本控制和按文件协作；`.eproj` 只保存工程配置、文件清单、稳定 ID 和符号摘要，不依赖它保存正文才能恢复项目；`.eindex.sqlite` 是可重建的索引缓存。打开 `.eproj` 会自动解析每个代码文件并生成表格投影；解析失败会中止打开并保留原文件。大量子程序当前会创建对应的 Qt 控件，尚未实现视口虚拟化。

## VS2022 风格工程壳层与 C++ 转换

当前界面采用 VS2022/深色主题的工作区组织方式：

- 标题栏显示 `EIDE · 易语言转 C++ IDE`，菜单按“文件、编辑、视图、项目、构建、调试、工具、窗口、帮助”分组。
 - 主工具栏与调试工具栏分两行横向排列；`Ctrl+F7` 生成 C++，`Ctrl+Shift+B` 构建，`Ctrl+Alt+F7` 检查项目，`F5` 打开调试配置。
- 左侧为“解决方案资源管理器”，按源文件、引用、生成文件、构建配置归类；声明结构放在所属代码文件下，C++ 混合代码只存在于源码编辑器中。
- 中央区域保持多代码文件 TAB；每个 TAB 对应一个独立 `.e` 纯文本源码文件，表格声明编辑和源码编辑共享同一文档状态。
- 底部输出区域提供错误列表、输出、构建和转换报告，属性面板显示当前工程节点的只读结构信息。

### 解决方案导航

- 源文件按工程清单的相对目录组织，目录优先、文件名自然排序（例如 `Config2.e` 在 `Config10.e` 前）；只显示文件名，完整路径和符号签名放在悬停提示中。不扫描磁盘或改变源码声明顺序。
- 程序集内按全局变量、数据类型、子程序归类，子程序内再区分参数、局部变量；只显示非空的声明分类。C++ 混合代码不生成独立树节点。
- 引用按项目、静态库、动态库、包含目录、源码目录、包引用分类；禁用项使用淡色图标与“禁用”文字，仍可选择查看属性。
- 默认展开项目和源文件目录，文件内声明、引用详情及构建信息保持折叠；不同节点使用统一 16px 语义图标，支持高 DPI 显示。
- 搜索支持名称、签名和路径，不区分大小写，兼容 `/` 与 `\`。命中时临时展开祖先，清空后恢复搜索前的折叠状态；文档刷新保留筛选、选中节点和展开状态，切换项目清空旧筛选。
- 左上角提供“定位当前代码文件”和“全部折叠”。定位会清除筛选并展开目标路径；全部折叠只保留项目根节点。普通代码页切换不强制展开符号详情。
- 右键菜单按节点类型提供打开代码页、打开源码、添加代码文件/子程序/声明、配置或启停模块引用、生成/构建等操作；不提供独立的 C++ 嵌入菜单或删除入口，C++ 代码直接在源码编辑器中维护。右键只改变树选择和属性预览，不会意外打开代码页。文件“从项目移除”不会删除磁盘上的 `.e` 源码，所有删除和结构修改都可通过撤销恢复。
- 分类节点只更新属性预览，不打开额外 TAB；文件与符号仍通过稳定 `(kind, node_id)` 导航。展开、筛选等视图状态仅保留在当前面板会话中，不写入源码、项目清单或索引。
- “生成文件”是生成目标位置的提示，不表示文件已经生成；构建配置来自 `BuildConfiguration`，新项目默认实际构建，预演模式可单独开启。

### 模块引用与 C++ 嵌入

`Program.module_references` 保存项目级依赖，支持 `project`、`static_library`、`dynamic_library`、`include_directory`、`source_directory` 和 `package` 类型，并记录 include 目录、库目录、链接库和编译定义。

`CodeFile.cpp_embeds` 保存从 `.e` 纯文本中解析出的 C++ 混合代码块，但它不是解决方案树节点，也没有独立编辑页或菜单入口。源码格式如下：

```text
#嵌入C开始 NativeCode2
#include <string>
int NativeAdd(int left, int right) { return left + right; }
#嵌入C结束
```

读取源码时兼容旧版 `.嵌入C++ 开始` / `.嵌入C++ 结束` 标记；保存时统一规范化为 `#嵌入C开始` / `#嵌入C结束`。因此 C++ 代码可与易语言源码在同一个 `.e` 文件中混合维护，后续转换器直接从同一份源码 AST 读取。

`.e` 仍是源码权威；`.eproj` 保存工程清单、引用配置、稳定 ID 和符号摘要；`.eindex.sqlite` 保存可重建索引。解析失败时保留草稿，不覆盖磁盘源码。

### C++ 转换与构建

`compiler/cpp_generator.py` 将 AST 生成可读的 `.cpp` 与 `CMakeLists.txt`；`compiler/build_manager.py` 负责生成、CMake 配置和构建命令编排；`ui/process_runner.py` 使用 `QProcess` 异步执行构建和运行命令。新项目默认执行实际构建，预演可单独开启。IDE 自动管理 `tools` 中的 CMake、Ninja、GCC/GDB；生成文件写入项目 `.eide/generated/cpp`，构建目录为 `.eide/build/<平台>/<配置>`，运行文件位于 `.eide/debug`。完整安装与打包步骤见 [IDE 环境说明](docs/ide_environment.md)。
