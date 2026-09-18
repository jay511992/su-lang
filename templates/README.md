# SuLang 系统项目模板

本目录保存新建项目使用的系统模板。每个 `.json` 文件代表一个模板，修改后重新打开“新建项目”对话框即可生效。

`mfc_component_library/` 是支持库开发模板，不出现在普通“新建项目”类型列表中。复制其中的
`my_component/` 到项目 `modules/`、用户模块目录或 IDE `lib/` 后，可直接开发依赖系统
`sulang-mfc-sdk` 的 MFC 组件。

常用字段：

- `id`：模板唯一标识，只能使用字母、数字、下划线和连字符。
- `name`、`description`：新建项目界面显示文本。
- `target_kind`：`executable`、`static`、`shared` 或 `module`。
- `subsystem`：`console`、`windows` 或 `library`。
- `ui_framework`：可选 UI 框架；`mfc` 表示项目使用 MFC 窗体模型和 MSVC 构建链。
- `initial_content`：初始结构，可为 `blank`、`startup` 或 `library`；未填写时兼容旧版 `has_startup`。
- `assembly_name`、`code_file_name`、`routine_name`：初始程序集、源码文件和子程序名称。
- `has_startup`：是否生成“_启动子程序”子程序。
- `startup_statements`：启动子程序中的速语言语句数组。
- `sample_statements`：库项目示例函数中的语句数组。
- `file_embeds`：代码文件级 C++ 嵌入，元素包含 `name` 和 `content`。
- `startup_embeds`：启动子程序内的 C++ 嵌入，元素包含 `name` 和 `content`。

系统首次运行时会自动生成内置模板文件。已有文件不会被覆盖，因此用户可以直接编辑这些模板。模板损坏时会跳过该文件，其他模板仍可正常使用。

