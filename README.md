# 易语言风格 IDE

这是一个以 AST 为核心、面向后续代码转换和模块扩展的中文结构化 IDE 原型。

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

保存 `项目.eproj` 时会生成：

```text
项目.eproj              # 版本化 JSON，AST 无损主文件
项目.e                    # 易语言风格源码交换文件
项目.eindex.sqlite      # SQLite 符号索引，便于后续搜索、跳转、补全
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
document.save("项目.eproj")
```

接口职责：

- `read_source()`：读取完整项目 `.e` 源码
- `write_source(source)`：解析并替换完整 AST
- `read_subroutine_source(id)`：读取单个子程序源码
- `write_subroutine_source(id, source)`：解析并更新单个子程序
- `save(path)`：校验后写入 `.eproj`、`.e` 和 SQLite 索引
- `validate()`：检查空名称、非法名称、重复名称和重复 ID
- `undo()` / `redo()`：统一 AST 快照撤销重做

界面以程序集为一个 `CodePage`，`read_source()` / `write_source(source)` 操作当前选中的子程序；写入成功后同步表格和源码，失败时抛出异常。`sync()` 提交当前页的单元格、正文及源码草稿，随后可从文档读取结构快照。源码视图只编辑当前子程序，切换成员不会丢弃其他成员的草稿。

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
    theme.qss           # 统一深色主题
model/                  # AST、数据类型、模型校验
state/                  # 文档状态、统一提交、撤销重做
    document.py         # 项目文档、校验提交、批量源码提交、持久化
    structure_editor.py # 不依赖 Qt 的程序集/子程序结构编辑命令
    subroutine_editor.py # 旧模块导入兼容入口
storage/                # JSON、.e、SQLite、路径规范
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

- 左侧：工作夹 / 支持库标签，支持程序结构筛选；程序树包含参数、局部变量与类型成员。
- 中央：底部代码页标签可拖动排序、关闭与重开。横向程序集 / 子程序下拉框使用真实节点 ID 导航，不生成示例节点。
- 右侧：选中节点的只读属性。未同步源码会显示提示；浏览属性和支持库不会修改代码。
- 底部：独立输出停靠区，保留八个标签，提供清空当前面板记录的操作。
- 查看菜单：分别切换工作夹、属性、输出，并可恢复默认布局。所有停靠面板都支持拖动、缩放、浮动与关闭。
- 状态栏：显示保存状态、光标行列、UTF-8 及当前 Python 主次版本。
- 无代码页时显示空白引导，不再强制重新打开最后关闭的标签。

快捷键：

| 操作 | 快捷键 |
| --- | --- |
| 新建项目 | Ctrl+N |
| 新建子程序 | Ctrl+Shift+N |
| 关闭代码页 | Ctrl+W |
| 下一个 / 上一个代码页 | Ctrl+Tab / Ctrl+Shift+Tab |
| 工作夹显隐 | Ctrl+B |
| 属性显隐 | Ctrl+Shift+F |
| 输出显隐 | Ctrl+` |
| 声明检查 | F5 |

**当前边界**：已实现下述内嵌连续表格编辑。属性面板仍只读，实际支持库加载、编译和执行后端尚未接入；F5 只做文档声明检查，停止操作禁用。

兼容 `from app import MainWindow, CodePage, CodeEditor`，代码页仍使用 `read_source()` / `write_source()`。页面导航不触发源码重解析，未完成输入可保留在原标签；保存流程继续通过 `ProjectDocument`。

`tests/test_ui.py` 覆盖面板显隐、布局恢复、真实节点导航、只读属性、草稿保留、关闭取消、JSON 保存后属性同步及小窗口布局。仅在无窗口 Qt 平台缺少字体时，测试进程会加载系统已有字体，不安装依赖、不修改系统字体。


## 代码区内嵌表格（2026-09-08）

按照示例图，**不是把声明放到独立属性页，而是在同一个代码编辑区内连续排列**：

```text
程序集声明表：窗口程序集名 / 保留 / 保留 / 备注
全局变量表（非空时）
子程序声明表：子程序名 / 返回值类型 / 公开 / 易包 / 备注
参数表（非空时）：参数名 / 类型 / 参考 / 可空 / 数组 / 备注
局部变量表（非空时）：变量名 / 类型 / 静态 / 数组 / 备注
代码正文：普通文本输入、缩进、语法高亮
下一个子程序声明表……
```

- 一个程序集对应一个底部 TAB；从树或成员下拉框选择子程序，只定位到该页相应块，不重复开页。
- 所有块共用外层滚动条。正文随行数增高，长行通过外层横向滚动访问，不在每个子程序中嵌套滚动框。
- 表格模式的正文行号在同一程序集页内连续编号，左侧行号与状态栏一致；正文空行计数，空子程序预留一行输入位置，声明表头和声明单元格不占正文行号。新增/删除/调整子程序及正文行数、撤销重做后自动更新，不修改 AST、节点 ID 或源码位置元数据。不同程序集分别从 1 开始；单子程序源码视图仍以当前源码文本从 1 编号。
- 双击 / F2 编辑声明；Tab / Shift+Tab 移动单元格；Enter 提交；Esc 放弃当前单元格输入。
- 类型列支持内置类型、自定义类型限定名称及可编辑的外部类型名。新参数和变量默认整数型；保留列只读。
- 页顶 `+ 子程序`、`+ 参数`、`+ 变量` 操作当前程序集/选中子程序；“更多”提供全局变量、删除/移动行和删除子程序。
- 在参数/变量表内使用 Insert / Enter 插入下一行、Ctrl+Delete 删除选中行、Alt+↑ / Alt+↓ 移动；支持右键菜单与 TSV 多行复制粘贴。
- 声明修改立即通过文档命令提交，正文在停止输入约 500ms 后提交；保存、模式切换、修改声明前也会提交正文。提交到文档不等于写入磁盘。
- Ctrl+Z / Ctrl+Y：未提交输入使用当前编辑器局部历史；已提交修改使用项目统一历史（上限 50 条）。插入/删除声明行、修改正文均可撤销。
- 无效名称、重复名称、错误类型或声明顺序会被拒绝。无效单元格不会关闭；切换失败时留在源码视图，显示错误并保留草稿。
- 同一程序集页的多个源码草稿作为一次原子文档提交：其中一份无效时，不会部分替换其他子程序。单页源码禁止夹带其他子程序/程序集/全局声明。
- 保存前提交当前仍在输入的单元格，再校验并保存 JSON、源码及符号索引；失败时不把界面标记为已保存。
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
- `ProjectDocument.write_subroutine_sources({id: source, ...})` 用于批量源码写入，校验后一次提交；原文无变化时不会生成多余历史或改写节点。
- `CodePage.current_editor()` / `MainWindow.current_editor()` 返回当前模式的正文/源码文本控件；兼容属性 `CodePage.editor` 专指当前子程序的源码控件，不用于结构化数据修改。

### 已验证与边界

测试覆盖连续布局、程序集 TAB 去重、单元格键盘/鼠标、类型与布尔值、行增删移动、剪贴板原子性、空表显隐、无效草稿保护、稳定 ID、元数据、批量源码提交、保存加载、撤销重做、窄窗口与正文滚动。

本轮实现的是易语言风格的声明表与代码正文组合，不是完整易语言兼容 IDE：未实现语义化流程树、断点调试、自动补全、窗口设计器、编译运行或原生易语言二进制项目兼容。正文保留为带稳定 ID 的语句文本及粗粒度 `kind`；任意代码转换仍需后续语法/语义解析。

`.eproj` 是保留全部结构字段、稳定 ID 和元数据的主文件；`.e` 是交换/展示格式，不包含 ID 或任意元数据。单子程序源码编辑保留正文空行，旧的完整项目 `.e` 导入器仍不是无损往返接口；需要无损重新打开时使用 `.eproj`。大量子程序当前会创建对应的 Qt 控件，尚未实现视口虚拟化。
