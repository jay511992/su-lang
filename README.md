# 易语言风格 IDE

这是一个以 AST 为核心、面向后续代码转换和模块扩展的中文结构化 IDE 原型。

## 环境

项目只使用本地虚拟环境，不向系统 Python 安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

当前验证环境为 Python 3.14。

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

界面代码页使用 `CodePage.read_source()` 和 `CodePage.write_source()`，保存前由主窗口同步回 `ProjectDocument`，因此不会把编辑器控件当作业务数据源。

## 目录规范

```text
app.py                  # 兼容启动入口
ui/                     # Qt 界面层
    main_window.py      # 主窗口、菜单、停靠区及文档接口编排
    code_editor.py      # 源码输入、行号及语法高亮
    code_page.py        # 程序集/成员导航及代码页读写接口
    panels.py           # 工作夹、支持库参考、只读属性及输出
    theme.qss           # 统一深色主题
model/                  # AST、数据类型、模型校验
state/                  # 文档状态、统一提交、撤销重做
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

**当前边界**：仍为源码编辑页，未完成连续表格化编辑、可写属性或实际支持库加载；F5 只做文档声明检查，不编译或执行代码。运行后端未接入，停止操作禁用。

兼容 `from app import MainWindow, CodePage, CodeEditor`，代码页仍使用 `read_source()` / `write_source()`。页面导航不触发源码重解析，未完成输入可保留在原标签；保存流程继续通过 `ProjectDocument`。

`tests/test_ui.py` 覆盖面板显隐、布局恢复、真实节点导航、只读属性、草稿保留、关闭取消、JSON 保存后属性同步及小窗口布局。仅在无窗口 Qt 平台缺少字体时，测试进程会加载系统已有字体，不安装依赖、不修改系统字体。
