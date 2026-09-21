# SuLang 系统项目模板

本目录保存新建项目使用的系统模板。每个 `.json` 文件代表一个模板，修改后重新打开“新建项目”对话框即可生效。

`mfc_component_library/` 是支持库开发模板，不出现在普通“新建项目”类型列表中。复制其中的
`my_component/` 到项目 `modules/`、用户模块目录或 IDE `lib/` 后，可直接开发依赖系统
`sulang-mfc-sdk` 的 MFC 组件。

常用字段：

- `id`：模板唯一标识，须以英文字母开头，后续只能使用英文字母、数字、下划线和连字符。
- `name`、`description`：新建项目界面显示文本。
- `target_kind`：`executable`、`static`、`shared` 或 `module`。
- `subsystem`：`console`、`windows` 或 `library`。
- `ui_framework`：可选 UI 框架；`mfc` 表示项目使用 MFC 窗体模型和 MSVC 构建链。
- `initial_content`：初始结构，可为 `blank`、`startup` 或 `library`；未填写时兼容旧版 `has_startup`。
- `assembly_name`、`code_file_name`、`routine_name`：初始程序集、源码文件和子程序名称。
- `has_startup`：旧版兼容字段；未填写 `initial_content` 时，`true` 选择 `startup`，`false` 选择 `library`，实际名称由 `routine_name` 决定。
- `startup_statements`：启动子程序中的速语言语句数组。
- `sample_statements`：库项目示例函数中的语句数组。
- `file_embeds`：代码文件级 C++ 嵌入，元素包含 `name` 和 `content`。
- `startup_embeds`：启动子程序内的 C++ 嵌入，元素包含 `name` 和 `content`。

JSON 不支持注释，字段说明统一维护在本文件中。内置窗口模板使用 `_启动窗口_创建完毕` 作为入口，构建同时兼容旧 `_启动子程序`；同一窗口项目不要同时声明两个入口。

模板数据结构、内置回退和显示顺序位于 `model/project_template_catalog.py`，文件加载与项目创建位于 `model/project_templates.py`。
修改内置模板时同步对应 JSON 与内置回退；新增自定义模板使用独立 ID，会排在内置模板之后。

加载时会补建缺失的内置模板文件，已有文件不会被覆盖。文件损坏或根节点不是对象时跳过该文件；缺少有效内置 ID 时只回退该 ID 的内置配置，其他模板保持可用。
`load_templates()` 每次读取磁盘，`PROJECT_TEMPLATES` 仅为启动时兼容快照；修改模板只影响后续新建项目。

