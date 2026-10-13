# SuLang（速语言）IDE

这是一个以 AST 为核心、面向后续代码转换和模块扩展的速语言结构化 IDE 原型，编辑体验保持易语言的表格式编程风格。

维护入口：[文档导航](docs/README.md) · [项目结构与维护](docs/项目结构与维护.md) · [配置说明](docs/配置说明.md) · [任务清单](docs/任务清单.md)。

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

也可以通过启动参数直接进入 IDE 并打开项目：

```powershell
.\.venv\Scripts\python.exe app.py path\to\项目.suproj
.\.venv\Scripts\python.exe app.py --open path\to\程序启动.su
.\.venv\Scripts\python.exe app.py --build path\to\项目.suproj
.\.venv\Scripts\python.exe app.py --debug path\to\项目.suproj
.\.venv\Scripts\python.exe app.py --run path\to\项目.suproj
```

位置参数或 `--open` 支持 `.suproj`、`.eproj`、`.su`、`.e` 文件；传入只包含一个项目文件的目录时会自动打开该项目。没有路径时仍显示启动页。

## 测试

日常按受影响模块选择测试，非复杂任务不运行全量。以模板模块为例：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_completion_context_and_type_combo.py
.\.venv\Scripts\python.exe -m ruff check --no-cache model/project_templates.py model/project_template_catalog.py
.\.venv\Scripts\python.exe -m mypy
```

CI、发布及复杂改动使用完整门禁，命令见[开发指南](docs/开发指南.md)。测试后需要打开可见 IDE 时，请使用未设置 `QT_QPA_PLATFORM` 的终端。

性能趋势与发布环境清单使用独立工具维护：

```powershell
.\.venv\Scripts\python.exe tools\benchmark_performance.py --samples 3 --editor-lines 5000 --include-build --output build\performance.json
.\.venv\Scripts\python.exe tools\generate_release_manifest.py --require-tools --check
```

性能数据只适合同机纵向比较，详见 [性能趋势基线](docs/性能基线.md)；发布所用的
Python、依赖和随附工具链版本及校验值见
[发布环境清单](docs/RELEASE_ENVIRONMENT.json)。

## 项目存储

新建项目提供六种内置类型：

- 空白项目：不预建程序集、源码或入口，第一次新建子程序时自动创建默认启动文件。
- 控制台程序：包含 `程序启动.su` 和 `_启动子程序`，可直接生成命令行程序。
- 窗口程序：包含 MFC 主窗体、窗体设计器和 Windows 启动入口。
- 静态库：包含 `库接口.su` 和公开示例函数，生成静态链接库。
- 动态库：包含可导出的公开示例函数，生成共享库。
- 模块库：包含公开模块入口，生成由宿主加载的 MODULE 动态库。

保存 `项目.suproj` 时会生成：

```text
项目.suproj             # 项目清单：配置、代码文件路径、界面数据和稳定 ID 索引，不含源码正文
src/*.su                # 代码文件：纯文本源码，打开/保存的唯一权威内容
```

项目同名汇总 `.su` 只在“导出源码”时显式生成，普通保存不会创建或更新它。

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
- `validate()`：检查空名称、非法名称、重复名称和重复 ID
- `undo()` / `redo()`：统一 AST 快照撤销重做

界面以程序集为一个 `CodePage`，`read_source()` / `write_source(source)` 操作当前选中的子程序；写入成功后同步表格和源码，失败时抛出异常。易源码视图使用 `.版本 2`、`.程序集`、`.子程序` 等固定声明，C++ 源码由独立转换器生成；表格视图与源码视图共同维护同一套稳定 ID AST。旧版 `.e` 工程仍使用兼容解析器。

## 目录规范

```text
app.py                  # 兼容启动入口
ui/                     # Qt 界面层
    main_window.py      # 主窗口、菜单、停靠区及文档接口编排
    project_lifecycle.py # 项目创建、打开、恢复、保存及关闭协调
    code_editor.py      # 源码输入、行号及语法高亮
    completion.py       # 补全过滤、候选绘制及行内插入
    text_input.py       # 粘贴、缩进与删除边界的纯文本规则
    editor_geometry.py  # 流程线、箭头与折叠标记的纯几何规则
    code_page.py        # 程序集页、成员导航、表格/源码切换与读写接口
    structured_editor.py # 同一滚动区内的程序集表、子程序块与正文
    table_models.py     # AST 快照映射到 QAbstractTableModel
    table_view.py       # 单元格委托、类型选择、行操作、TSV 剪贴板
    panels.py           # 工作夹、支持库参考、只读属性及输出
    solution_tree.py     # 项目树只读投影、分类、目录排序与稳定导航键
    icons.py             # 缓存的语义图标与高 DPI 渲染
    startup_page.py      # VS 风格启动页与最近项目入口
    theme.qss           # 统一深色主题
model/                  # AST、数据类型、模型校验
state/                  # 文档状态、统一提交、撤销重做
    document.py         # 项目文档、校验提交、批量源码提交、持久化
    structure_editor.py # 不依赖 Qt 的程序集/子程序结构编辑命令
    subroutine_editor.py # 旧模块导入兼容入口
converter/              # 源码 → AST → C++ 工程转换管线
compiler/               # C++ 生成、直接编译、工具链连接器和工程导出
modules/                # C++ 支持库清单、发现和依赖解析
docs/                   # 架构和支持库开发文档
tests/                  # 核心契约及 Qt 界面回归测试
docs/架构设计.md    # 产品和技术设计基线
docs/性能基线.md     # 启动与大型编辑器性能趋势口径
docs/RELEASE_ENVIRONMENT.json # 可复现发布环境及工具链校验清单
```

新增功能时建议遵循：

1. 先在 `model` 增加数据结构和稳定 ID。
2. 在 `state` 增加统一修改接口，所有修改走 `commit()`。
3. 在 `storage` 增加序列化或索引字段，并递增 schema 迁移版本。
4. 最后在 `ui/` 接入界面，`app.py` 仅保留兼容入口，不在控件中保存业务状态。
5. 为 AST 往返、保存加载和旧版本迁移添加测试。


## 界面整理（2026-09-08）

沿用 `docs/架构设计.md` 的分层设计和深色主题，保留项目文档、AST 与存储接口。

- 左侧：工作夹 / 支持库标签，支持程序结构筛选；程序树按“代码文件 → 程序集 → 子程序”展示参数、局部变量与类型成员。
- 中央：每个代码文件对应独立底部代码页 TAB，可拖动排序、关闭与重开；程序集 / 子程序下拉框使用真实节点 ID 跨文件导航，不生成示例节点。
- 右侧：选中节点的只读属性。未同步源码会显示提示；浏览属性和支持库不会修改代码。
- 底部：独立输出停靠区，保留八个标签，提供清空当前面板记录的操作。
- 查看菜单：分别切换工作夹、属性、输出，并可恢复默认布局。所有停靠面板都支持拖动、缩放、浮动与关闭。
- 状态栏：显示保存状态、光标行列、UTF-8 及当前 Python 主次版本。
- 无代码页时显示空白引导，不再强制重新打开最后关闭的标签。

### 工具栏、构建与调试

顶部使用两行固定的横向工具栏。第一行是主工具栏，第二行是独立调试工具栏；菜单与工具栏复用同一批 `QAction`，保持快捷键、启用状态和提示一致：

- 主工具栏从左到右为：新建/打开/保存/全部保存 → 撤销/重做/剪切/复制/粘贴 → 配置/平台 → 编译/重新编译/清理/检查 → 项目环境/检测开发环境。
- 调试工具栏独立位于主工具栏下一行，从左到右为：启动调试/不调试运行 → 重启/停止 → 中断/单步跳过/单步执行/跳出函数 → 切换断点/删除所有断点。调试相关操作不再挤占构建和环境按钮所在的主工具栏。
- 编译、重新编译、清理、检查、项目环境和检测开发环境均为独立按钮，单击直接执行，无下拉菜单。“新建”箭头保留代码文件、子程序和模块引用；“启动调试”保留下拉入口，同时“不调试运行”作为调试工具栏中的独立按钮显示。
- 源码导出等低频文件操作保留在菜单；剪切/复制/粘贴保留在主工具栏、编辑菜单及原有快捷键中。调用堆栈、监视、变量、错误列表和构建输出由底部标签切换，不在工具栏重复占位。调试运行状态显示在状态栏，不显示额外工作区标语。
- “视图 → 工具栏”提供“主工具栏”和“调试工具栏”两个显隐选项，恢复默认布局会同时恢复两行工具栏；最小窗口下仍保持横向排列，不产生第三条工具栏。
- 配置/平台下拉框按最长选项和当前字体自适应，不写死像素宽度、不随选中项反复伸缩；箭头区域与文字、图标分开，长配置名和弹出选项完整显示。
- 点击下拉框文字或箭头时，文字位置和基线保持不变；无论当前选择第几项，列表从控件底部展开，不按当前项反向上移覆盖控件。仅屏幕下方空间不足时保留 Qt 的屏幕边界处理。
- 项目环境对话框分为“构建配置”“运行与调试”“环境变量”三页，配置写入 `.eproj` 的 `Program.metadata["build_configuration"]`，不写入 `.e` 源码。
- 构建目录按 `build/<平台>/<配置>` 隔离；生成目录和构建目录经过项目边界校验；工作目录和可执行程序在启动前检查是否存在，允许使用项目外的工具，环境变量只覆盖子进程、不修改系统环境。
- `Ctrl+Shift+B` 按当前模式构建并生成完整 C++ 中间项目，`Ctrl+Alt+F7` 检查项目，`F5` 使用当前配置直接启动调试，`Ctrl+F5` 启动已有程序，`Shift+F5` 停止运行或取消构建；构建、运行和调试过程及错误统一显示在底部日志。

当前调试按项目工具链选择后端：MinGW 使用 GDB/MI，MFC/MSVC 使用随附 CDB/PDB。`F9` 可在源码或表格正文设置断点，程序暂停后可使用 `F10/F11/Shift+F11` 单步，并查看调用堆栈、局部变量或求值表达式。`Ctrl+F5` 提供异步不调试运行，支持参数、工作目录、项目环境、输出捕获、停止和重新启动。功能依赖带调试信息的可执行文件、源码映射和可用的原生调试器；完整表达式级编译诊断仍不在当前范围内。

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
| 构建 | Ctrl+Shift+B |
| 开始执行（不调试） | Ctrl+F5 |
| 停止运行 / 取消构建 | Shift+F5 |

**当前边界**：已实现内嵌连续表格编辑、C++ 工程生成、直接编译构建编排、工具链检测、C/C++ 工程导出、支持库清单加载，以及 MinGW GDB/MI 和 MFC CDB 原生调试。属性面板仍只读；完整表达式级编译诊断仍待后续完善。

兼容 `from app import MainWindow, CodePage, CodeEditor`，代码页仍使用 `read_source()` / `write_source()`。页面导航不触发源码重解析，未完成输入可保留在原标签；保存流程继续通过 `ProjectDocument`。

面板、布局、导航、代码文件和草稿行为由 `tests/test_declaration_table_events.py`、`tests/test_new_subroutine_integration.py`、`tests/test_diagnostic_and_routine_properties.py` 及相关 Qt 回归覆盖。仅在无窗口 Qt 平台缺少字体时，测试进程会加载系统已有字体，不安装依赖、不修改系统字体。


## 代码区内嵌表格（2026-09-08）

按照示例图，**不是把声明放到独立属性页，而是在同一个代码编辑区内连续排列**：

```text
程序集声明表：程序集名 / 保留 / 保留 / 备注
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
- 鼠标拖动选择结构行时，表头同步显示选区颜色，类似文档编辑器的连续选区；表格、表头、行号栏、表格周边空白和正文都可作为选择起点，选区背景统一使用表格选区颜色。选择表格时正文不再显示当前行背景，避免两种高亮叠加。表头可单击选中整张表，也可作为鼠标拖动选择的起点或终点。单个单元格不绘制焦点边框，文本编辑仍保留光标和文字选择，Ctrl / Shift 多选仍有范围提示。
- 表格四周统一为 1px 外框，网格只绘制内部行列分隔线；末行、末列及表头末列不与外框重复描边，编辑状态仍保留内部网格。
- 公开、参考、可空、数组、静态等布尔单元格默认留空，不画方形选择框；单击单元格任意位置切换居中小勾，空格键也可切换，支持撤销重做。
- 子程序不再包含“易包”选项或 `is_package` 字段（AST schema 4）；旧 JSON 字段及旧源码声明中的“易包”标志可读取并忽略，下次保存输出规范声明，不影响备注中的同名文本和项目模块引用。
- 类型列支持内置类型、自定义类型限定名称及可编辑的外部类型名。新参数和变量默认整数型；保留列只读。
- 页顶 `+ 子程序`、`+ 参数`、`+ 变量` 操作当前程序集/选中子程序；“更多”提供全局变量、删除/移动行和删除子程序。
- 在参数/变量表内使用 Insert / Enter 插入下一行、Ctrl+Delete 删除选中行、Alt+↑ / Alt+↓ 移动；支持右键菜单与 TSV 多行复制粘贴。
- 声明修改立即通过文档命令提交，正文在停止输入约 500ms 后提交；保存、模式切换、修改声明前也会提交正文。提交到文档不等于写入磁盘。
- Ctrl+Z / Ctrl+Y：未提交输入使用当前编辑器局部历史；已提交修改使用项目统一历史（上限 50 条）。插入/删除声明行、修改正文均可撤销。
- 无效名称、重复名称、错误类型或声明顺序会被拒绝。无效单元格不会关闭；切换失败时留在表格编辑面，显示错误并保留草稿。
- 表格声明与子程序正文是唯一编辑入口；易源码和 C++ 源码均为只读视图，由当前结构实时序列化生成。
- 流程块内只有缩进占位的空行按 Backspace 会删除整行，光标移动到上一条可见正文；隐藏的“否则/如果结束”结构行不会接收光标。
- 表格模式正文不再保存可编辑的前导空格；每行逻辑缩进记录在编辑器行状态中，流程解析和源码提交时自动恢复，嵌套层级由流程线槽位表达。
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

本轮实现的是易语言风格的声明表与代码正文组合，不是完整易语言兼容 IDE。当前已提供语法候选补全、流程结构解析、C++ 生成与编译、普通运行、MinGW GDB/MI 调试及 MFC CDB/PDB 调试；尚未实现原生易语言二进制项目兼容和任意易语言语法的完整转换。转换范围以现有语法注册表、模块清单和诊断结果为准。


## VS2022 风格工程壳层与 C++ 转换

当前界面采用 VS2022/深色主题的工作区组织方式：

- 标题栏显示 `EIDE · 易语言转 C++ IDE`，菜单按“文件、编辑、视图、项目、构建、调试、工具、窗口、帮助”分组。
 - 主工具栏与调试工具栏分两行横向排列；`Ctrl+Shift+B` 构建，`Ctrl+Alt+F7` 检查项目，`F5` 打开调试配置。
- 每个 IDE 窗口只加载一个项目，打开或新建项目时替换当前项目；有未保存修改时可保存、放弃或取消切换。
- 左侧“项目”树直接显示窗口、代码、资源、引用、全局变量、数据类型、模块七个分类，不显示项目名称父节点；C++ 混合代码只存在于源码编辑器中。
- 中央区域保持多代码文件 TAB；每个 TAB 以表格声明和正文编辑结构，易源码/C++ 源码页只读显示对应生成结果。
- 底部输出区域提供错误列表、输出、构建和转换报告，属性面板显示当前工程节点的只读结构信息。

### 项目导航

- 代码文件按项目清单的相对目录组织，目录优先、文件名自然排序（例如 `Config2.su` 在 `Config10.su` 前）；只显示文件名，完整路径和符号签名放在悬停提示中。不扫描磁盘或改变源码声明顺序。
- 代码文件下显示子程序，全局变量与数据类型分别放在顶层分类中，参数及局部变量在代码页编辑。C++ 混合代码不生成独立树节点。
- 项目、包含目录与源码目录等依赖显示在“引用”，静态库、动态库、模块库与包显示在“模块”；禁用项使用淡色图标与“禁用”文字，仍可选择查看属性。
- 项目树、支持库树和系统语法树的所有节点默认收缩；搜索和定位只在当前操作期间临时展开祖先，刷新后不保存展开状态。不同节点使用统一 16px 语义图标，支持高 DPI 显示。
- 搜索支持名称、签名和路径，不区分大小写，兼容 `/` 与 `\`。命中时临时展开祖先，清空后恢复搜索前的折叠状态；文档刷新保留筛选和选中节点，无筛选时恢复默认展开状态，切换项目清空旧筛选。
- 左上角提供“定位当前代码文件”和“全部折叠”。定位会清除筛选并展开目标路径；全部折叠清除筛选并收起七个顶层分类。普通代码页切换不强制展开符号详情。
- 树的空白区域右键提供当前项目的新建、保存、检查、构建、运行、环境配置、刷新和属性命令。
- 支持库树顶层节点带有项目复选框；勾选会启用当前项目中的支持库，取消勾选会禁用，状态保存到当前项目配置，不影响其他项目。
- 右键菜单按节点类型提供打开代码页、查看源码、添加代码文件/子程序/声明、配置或启停模块引用、构建等操作；代码文件可移动到项目内相对目录，留空可移回项目根目录。移动和“从项目移除”只更新项目关系，不会移动或删除旧磁盘 `.su` / `.e` 源码，均可通过撤销恢复；保存后确认新路径源码正确，再自行清理旧文件。右键只改变树选择和属性预览，不会意外打开代码页。
- 点击“全局变量”“数据类型”“资源”分类可打开对应表格，其余分类用于导航和属性预览；文件与符号通过稳定 `(kind, node_id)` 导航。展开、筛选等视图状态仅保留在当前面板会话中，不写入源码、项目清单或索引。
- 构建配置通过“项目环境…”维护，新项目默认实际构建，构建时自动生成完整 C++ 文件集并直接调用本地 C++ 编译器。

### 模块引用与 C++ 嵌入

`Program.module_references` 保存项目级依赖，支持 `project`、`static_library`、`dynamic_library`、`module_library`、`include_directory`、`source_directory` 和 `package` 类型，并记录 include 目录、库目录、链接库、编译定义、头文件、源码、运行时文件和备注。支持库清单可从详情页一键加入项目，依赖会按拓扑顺序自动写入；项目候选只包含已启用的稳定 `module_id` 引用。模块引用配置窗口可直接维护这些字段；构建会先验证启用引用的源码和运行时文件，再将可执行文件与 DLL/共享库作为一组事务式发布到同一产物目录，缺失、同名或复制失败均不会报告伪成功。

`CodeFile.cpp_embeds` 保存从 `.e` 纯文本中解析出的 C++ 混合代码块，但它不是项目树节点，也没有独立编辑页或菜单入口。源码格式如下：

```text
#嵌入C开始 NativeCode2
#include <string>
int NativeAdd(int left, int right) { return left + right; }
#嵌入C结束
```

读取源码时兼容旧版 `.嵌入C++ 开始` / `.嵌入C++ 结束` 标记；保存时统一规范化为 `#嵌入C开始` / `#嵌入C结束`。因此 C++ 代码可与易语言源码在同一个 `.e` 文件中混合维护，后续转换器直接从同一份源码 AST 读取。


### C++ 转换与构建

`compiler/cpp_generator.py` 将 AST 生成实际参与编译的 `.cpp`；代码页中的“C++源码”只在内存中转换当前 `.su`，只包含当前文件实际使用的标准头和支持库头，不写入完整项目。生成代码保留程序集、函数、参数和变量的源码名称，同一 C++ 作用域重名时才追加数字。`converter/pipeline.py` 的 `convert_code_file()` 使用同一单文件入口；`compiler/build_manager.py` 仅在编译或重新构建时生成完整 C++ 文件集并调用 C++ 编译器。显式“导出 C++ 项目”仍用于生成可独立使用的工程。Windows 托管模式自动使用 `tools/msvc` 中按位数匹配的 MSVC/CDB；手动 GCC/Clang 项目由配置提供外部编译器和调试器。服务接口的预演模式只返回命令计划，不探测工具、创建目录或启动进程。生成文件写入项目 `.sulang/generated/cpp`，Debug 缓存位于 `.sulang/build/<平台>/Debug`，发布产物位于 `build/<平台>/<配置>`，运行工作目录位于 `.sulang/debug`。MSVC 构建会校验目标 PE 架构，平台不匹配时停止发布。完整安装与打包步骤见 [IDE 环境说明](docs/IDE环境说明.md)。




