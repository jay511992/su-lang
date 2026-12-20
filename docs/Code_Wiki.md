# SuLang IDE Code Wiki

> 适用版本：`sulang-ide 0.1.0`（原型阶段）　基线提交：`757776f`（main，2026-12-20）
> 本文档由仓库源码静态核对生成，所有结论均标注了可复核的文件位置（`文件:行号`）。
> 配套文档：[界面组件完整性检查报告](界面组件完整性检查报告.md)

---

## 1. 项目概览

| 项目 | 内容 |
| --- | --- |
| 名称 | SuLang（速语言）IDE |
| 定位 | 面向中文结构化编程的 Windows 桌面 IDE，以易语言风格的表格编辑为核心 |
| 语言/框架 | Python 3.10+（开发用 3.14），PySide6 ≥ 6.6（Qt 6） |
| 目标产物 | 使用 LLVM-MinGW 编译的 Win32 / x64 原生 EXE、静态库、动态库、模块库 |
| 编译后端 | 自研 C++ 代码生成器 + `clang++`/`llvm-ar`/`windres`，可选 `sccache` 加速 |
| 界面渲染 | 双后端：DUI（duilib 自绘控件）与 Win32（系统原生控件） |
| 工程格式 | `.suproj`（JSON 工程清单）+ `.su`（纯文本源码） |
| 辅助服务 | `backend/`（Node.js/TypeScript）提供支持库中心、更新与反馈 |
| 许可证 | MIT（自有代码），第三方见 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) |

### 1.1 一句话数据流

```
.su 源码 ──解析──> Program(AST) ──校验──> CppGenerator ──> DuiProjectGenerator / Win32Generator
     └─ WindowForm(窗体模型) ──> .rc/.xml 资源 ──> BuildManager ──> LLVM-MinGW ──> .exe
                                                      └─ 调试：LLDB-MI / GDB ──> 源映射回易声明
```

---

## 2. 分层架构

项目强制单向依赖，禁止反向引用（[pyproject.toml#L114-L117](../pyproject.toml#L114-L117) 的覆盖率统计范围即为核心层）：

```
┌──────────────────────────────────────────────────────────────┐
│ ui/            主窗口、编辑器族、窗体设计器、面板、对话框        │  Qt 依赖仅限此层
├──────────────────────────────────────────────────────────────┤
│ services/      构建、调试、项目、源码工作区、易工程导入          │  无 Qt 依赖
├──────────────────────────────────────────────────────────────┤
│ state/         文档事务（撤销/重做）、窗体编辑、结构编辑          │
├──────────────────────────────────────────────────────────────┤
│ model/  storage/   纯数据模型 / 持久化与序列化                  │  model 不依赖任何上层
├──────────────────────────────────────────────────────────────┤
│ compiler/  modules/  debug/   代码生成、支持库解析、调试器协议     │  可被 services 调用
└──────────────────────────────────────────────────────────────┘
```

关键约束与证据：

| 约束 | 证据 |
| --- | --- |
| `services/` 不导入 Qt | [services/\_\_init\_\_.py](../services/__init__.py) 说明「Application services independent from Qt widgets」；`services/debug_transition.py` 注释明确「工作线程不访问界面对象」 |
| `ui/` 通过协议接口反向注入 | [ui/main_window_protocol.py](../ui/main_window_protocol.py) 定义 `BuildMixin`/`DebugMixin` 依赖的宿主协议，避免 mixin 直接依赖 `MainWindow` |
| 插件只依赖公共契约 | [ide_api/contracts.py](../ide_api/contracts.py)、[ide_api/\_\_init\_\_.py](../ide_api/__init__.py) 不导出 Qt 控件或可变 AST |
| `model/` 不依赖 Qt/DUI | [model/window_form.py](../model/window_form.py) 为「独立于 Qt/DUI 的窗体文档模型」 |
| 调试器协议与界面解耦 | [debug/session.py](../debug/session.py) 只处理 MI 协议；界面轮询由 `services/debug_service.py`、`ui/debug_mixin.py` 承担 |

---

## 3. 目录与模块职责

### 3.1 顶层入口

| 文件 | 职责 | 关键符号 |
| --- | --- | --- |
| [app.py](../app.py) | 进程入口：解析启动参数、配置日志、抑制 Qt 噪声、选择启动页/工作区 | `main()`、`_parse_startup_args()`、`_resolve_open_path()` |
| [logging_config.py](../logging_config.py) | 统一日志配置 | `configure_logging()` |
| [project_formats.py](../project_formats.py) | 工程文件后缀/格式常量 | — |
| [compiler/cli.py](../compiler/cli.py) | 无界面编译入口（安装后为 `suc`） | `main()`、`_parser()`、`_export()` |

启动流程（[app.py#L63-L113](../app.py#L63-L113)）：

1. `configure_logging()` 初始化日志；
2. 安装 `qInstallMessageHandler`，仅保留 `QtCriticalMsg`；
3. `QApplication` + `Fusion` 样式 + 组织名 `SuLang`；
4. 无目标 → `StartupWindow`（欢迎页）；有目标 → `MainWindow` 并用 `QTimer.singleShot(0, ...)` 异步打开；
5. 支持 `--build` / `--debug` / `--run` 三种开机动作，分别映射 `build_cpp_project` / `run_project` / `start_without_debug`。

### 3.2 `model/` —— 纯数据模型（29 个模块）

| 模块 | 职责 |
| --- | --- |
| [ast.py](../model/ast.py) | 核心 AST：`Program`/`Assembly`/`Subroutine`/`Statement`/`Variable`/`DataType`/`TypeDefinition` |
| [flow_ast.py](../model/flow_ast.py) / [flow_commands.py](../model/flow_commands.py) | 系统流程（判断/循环等）AST 与命令注册表 |
| [window_form.py](../model/window_form.py) | 窗体文档模型：`WindowForm`、`WindowComponent`、`ComponentDefinition`、DUI/Win32 适配定义、组件注册表 |
| [component_events.py](../model/component_events.py) / [form_events.py](../model/form_events.py) | 组件事件与窗体事件元数据注册表（key → 中文名/参数/返回类型） |
| [component_font.py](../model/component_font.py) | 字体成员的中文名 ↔ C++ 字段 ↔ 工程属性映射 |
| [component_cursor.py](../model/component_cursor.py) | 鼠标指针资源（Base64 持久化，保留易工程字节集） |
| [build_configuration.py](../model/build_configuration.py) | 构建配置：平台（Win32/x64）、Debug/Release、目标类型 |
| [project_metadata.py](../model/project_metadata.py) | `Program.metadata` 的类型化投影与校验 |
| [project_templates.py](../model/project_templates.py) / [project_template_catalog.py](../model/project_template_catalog.py) | 模板加载与项目创建 / 模板数据契约 |
| [validator.py](../model/validator.py) | 模型级校验（声明、引用、类型） |
| [identifiers.py](../model/identifiers.py) / [source_identity.py](../model/source_identity.py) | 标识符统一规则 / 节点稳定 ID 指纹 |
| [breakpoints.py](../model/breakpoints.py) | 断点数据结构与集合管理（与调试器无关） |
| [class_symbols.py](../model/class_symbols.py) | 类与对象作用域解析（补全、校验、生成共用） |
| [editor_settings.py](../model/editor_settings.py) / [editor_styles.py](../model/editor_styles.py) / [e_language_colors.py](../model/e_language_colors.py) | 编辑器设置、样式与语法配色 |
| [module_fields.py](../model/module_fields.py) / [reference_kinds.py](../model/reference_kinds.py) / [dll_commands.py](../model/dll_commands.py) | 模块引用字段规范化、依赖分类、DLL 命令读取 |
| [resources.py](../model/resources.py) / [format_versions.py](../model/format_versions.py) / [data_types.py](../model/data_types.py) / [declarations.py](../model/declarations.py) / [editor_symbols.py](../model/editor_symbols.py) / [project_entry.py](../model/project_entry.py) | 资源索引、格式版本唯一来源、数据类型、声明、编辑符号、项目入口规则 |

核心数据结构：

- **稳定节点 ID**：语句/子程序/组件的 ID 一旦生成即写回工程文件，撤销重做、断点绑定、事件绑定均以 ID 为锚点，避免行号漂移导致错绑。
- **`WindowForm`**（[model/window_form.py#L603-L634](../model/window_form.py#L603-L634)）：`id`/`name`/`title`/`width`/`height`/`components`/`properties`/`events`/`assembly_id`。
- **窗体级属性**（[model/window_form.py#L457-L463](../model/window_form.py#L457-L463)）：`resizable`、`minimize_button`、`maximize_button`、`start_centered`、`menu_items` —— **仅 5 项**，这是窗口能力的关键边界（见检查报告）。
- **组件级属性默认值**：由支持库清单 `property_defaults` 注入，几何属性与 `text` 单独存放（[model/window_form.py#L465-L474](../model/window_form.py#L465-L474)）。

### 3.3 `state/` —— 编辑事务层（8 个模块）

| 模块 | 职责 |
| --- | --- |
| [document.py](../state/document.py) | `ProjectDocument`：脏标记、快照、哈希、`commit()`/`commit_validated()`、`undo()`/`redo()`、自动保存、恢复文件、源码读写、断点读写、构建配置 |
| [history.py](../state/history.py) | 撤销/重做历史条目 |
| [form_editor.py](../state/form_editor.py) | `FormEditor`：增删改组件、复制粘贴、层级调整、创建/清除事件处理子程序、改窗体尺寸 |
| [structure_editor.py](../state/structure_editor.py) | 表格结构编辑（程序集/子程序/参数/变量/语句区段） |
| [dll_declaration_editor.py](../state/dll_declaration_editor.py) | DLL 声明表编辑事务 |
| [breakpoint_binding.py](../state/breakpoint_binding.py) | 断点与稳定语句 ID 绑定、迁移、行号归一化 |
| [node_matching.py](../state/node_matching.py) / [sequence_changes.py](../state/sequence_changes.py) | 基于内容键的节点配对与稳定 ID 保留 / 序列原位替换 |

`ProjectDocument.commit(description, operation)` 是全部编辑的唯一写入通道：变更在快照副本上执行、校验通过后替换当前 `Program` 并压入历史，这一设计同时服务撤销重做与「AI 建议变更」的审阅落盘。

### 3.4 `storage/` —— 持久化（15 个模块）

| 模块 | 职责 |
| --- | --- |
| [project_store.py](../storage/project_store.py) | `.suproj` 读写与版本迁移 |
| [source_serializer.py](../storage/source_serializer.py) | `.su` 文本 ↔ AST 的双向序列化（1224 行，格式核心） |
| [atomic_file.py](../storage/atomic_file.py) / [project_staging.py](../storage/project_staging.py) | 原子写 / 新建工程同卷暂存后发布 |
| [project_lock.py](../storage/project_lock.py) | 按项目目录的单实例锁，进程异常退出由系统释放 |
| [project_baseline.py](../storage/project_baseline.py) | 项目文件基线（忽略平台换行差异） |
| [project_assets.py](../storage/project_assets.py) | 外部资源复制进 `resources/` 并返回相对路径 |
| [recovery_files.py](../storage/recovery_files.py) | 每份文档独立恢复文件，兼容旧的单文件格式 |
| [recent_projects.py](../storage/recent_projects.py) / [user_settings.py](../storage/user_settings.py) / [editor_settings.py](../storage/editor_settings.py) | 最近项目、用户设置命名空间、编辑器设置持久化 |
| [source_file_cache.py](../storage/source_file_cache.py) / [source_file_store.py](../storage/source_file_store.py) | 源文件内容缓存与独立快照 |

### 3.5 `modules/` —— 支持库与语法引擎（20 个模块）

| 模块 | 职责 |
| --- | --- |
| [loader.py](../modules/loader.py) | `ModuleLoader.discover()` 扫描 `lib/`；`ModuleRegistry` 管理清单、依赖解析、组件装载、DUI 运行时 |
| [manifest.py](../modules/manifest.py) | `.sulib` 清单解析与校验（id/版本/ABI/依赖/文件清单） |
| [header_parser.py](../modules/header_parser.py) | 解析 C++ 头文件的 `@component`/`@name`/`@type`/`SUSANG_DUI_PROPERTY` 等元数据注释 |
| [component_header.py](../modules/component_header.py) | 把头文件元数据组装成 DUI 组件定义（属性/方法/事件/DUI 适配） |
| [dui_component_runtime.py](../modules/dui_component_runtime.py) | DUI 组件运行时描述（供生成器注入控件工厂） |
| [syntax_registry.py](../modules/syntax_registry.py) / [core_syntax.py](../modules/core_syntax.py) / [source_syntax.py](../modules/source_syntax.py) | 语法符号注册表 / 核心语法 / 易源码预检（保护字面量与备注） |
| [call_validation.py](../modules/call_validation.py) | 函数调用签名校验，合并为单条定位诊断（942 行） |
| [symbols.py](../modules/symbols.py) / [pinyin.py](../modules/pinyin.py) | 补全符号索引 / 中文拼音检索（可选依赖，缺失走内置兼容路径） |
| [system_keywords.py](../modules/system_keywords.py) / [code_formatter.py](../modules/code_formatter.py) / [code_punctuation.py](../modules/code_punctuation.py) | 布尔比较关键词、基础格式化、标点规范化 |
| [library_classes.py](../modules/library_classes.py) / [reference_sync.py](../modules/reference_sync.py) / [compatibility.py](../modules/compatibility.py) | 支持库类模块桥接 / 构建引用快照刷新 / 兼容性判定 |
| [header_paths.py](../modules/header_paths.py) / [code_context.py](../modules/code_context.py) / [debug_output.py](../modules/debug_output.py) | 头文件路径解析 / 候选上下文识别 / 调试输出命令 |

### 3.6 `compiler/` —— 代码生成与构建（22 个模块）

| 模块 | 职责 |
| --- | --- |
| [cpp_generator.py](../compiler/cpp_generator.py) | 易源码 AST → C++（2885 行）。`CppGenerator.generate()` 产出 `CppProject`（含 `.cpp`/`.h`/`CMakeLists.txt` 与源码行映射 `GeneratedSourceMapping`） |
| [dui_generator.py](../compiler/dui_generator.py) | DUI 窗体 → XML 布局 + `CPaintManagerUI` 宿主 + 事件路由 + `.rc` 资源脚本（1496 行） |
| [win32_generator.py](../compiler/win32_generator.py) | 单窗体项目 → 使用系统控件的 LLVM-MinGW 工程 |
| [build_manager.py](../compiler/build_manager.py) | 构建编排：`plan()`/`build()`/`execute_plan()`/`_compile()`/`_run_compile()`，并行编译、产物发布、指纹复用（1778 行） |
| [llvm_mingw.py](../compiler/llvm_mingw.py) / [environment.py](../compiler/environment.py) / [connector.py](../compiler/connector.py) | LLVM-MinGW 后端、工具链环境探测、编译器连接校验 |
| [process_executor.py](../compiler/process_executor.py) | 可取消进程执行器（不依赖 Qt） |
| [object_cache.py](../compiler/object_cache.py) / [llvm_inputs.py](../compiler/llvm_inputs.py) / [output_integrity.py](../compiler/output_integrity.py) | 目标文件缓存（依赖 `.d` 文件）、构建输入签名、主产物完整性校验 |
| [cache_wrapper.py](../compiler/cache_wrapper.py) | sccache 跨项目缓存包装层：仅包裹 `clang++ -c`，未检测到则优雅降级 |
| [dll_bridge.py](../compiler/dll_bridge.py) | 从 DLL 声明生成动态调用桥 |
| [picture_assets.py](../compiler/picture_assets.py) | 窗体图片编入 EXE 资源（而非复制到旁边） |
| [debug_output_runtime.py](../compiler/debug_output_runtime.py) | 仅 IDE 调试构建启用的 C++ 输出适配器 |
| [designer_scene.py](../compiler/designer_scene.py) / [build_designer.py](../compiler/build_designer.py) | 设计器快照 → DUI 宿主 XML / 独立编译原生设计宿主 |
| [export_c_project.py](../compiler/export_c_project.py) / [cli.py](../compiler/cli.py) | 导出 C 工程 / `suc` 命令行编译 |

**构建编排要点**（[compiler/build_manager.py](../compiler/build_manager.py)）：

1. `_build_fingerprint()` 生成顶层指纹，命中且产物完整则跳过整条编译链（L1 缓存）；
2. `_build_commands()` 生成编译/资源/归档/链接命令序列，源文件 `.c`/`.cpp`/`-c` 与 `windres` 命令进入并行池；
3. `_run_compile()` 用 `ThreadPoolExecutor` 并行执行编译任务，链接与 `llvm-ar` 串行收尾；
4. `cache_wrapper` 只为 `clang++ -c` 加 sccache 包装，`windres`/`llvm-ar`/链接显式排除（否则报 `Compiler not supported: Missing output file`）；
5. `_publish_compile_output()` 统一发布主产物、运行库与 PDB。

### 3.7 `debug/` 与调试链路

| 模块 | 职责 |
| --- | --- |
| [debug/session.py](../debug/session.py) | `DebugSession` 抽象 + `MiDebuggerSession`（LLDB-MI / GDB-MI）：启动、继续、暂停、单步、断点增删启停、表达式求值、变量/栈帧/线程 |
| [debug/response_queue.py](../debug/response_queue.py) | 协议行可靠传递 + 普通输出按行数/字符数保留最近记录 |
| [debug/source_map.py](../debug/source_map.py) | 生成 C++ 行 → 易源码行的映射 |
| [debug/breakpoints.py](../debug/breakpoints.py) | 断点类型兼容重导出 |
| [services/debug_service.py](../services/debug_service.py) / [debug_inspection.py](../services/debug_inspection.py) / [debug_transition.py](../services/debug_transition.py) | 生命周期任务编排、暂停期间串行表达式/帧查询、工作线程与 Qt 隔离 |

界面侧由 `ui/debug_mixin.py` 轮询 `DebugEvent` 并通过 `ui/source_line_map.py` 把执行位置还原到表格行。

### 3.8 `ui/` —— 界面层（63 个模块）

主窗口与生命周期：

| 模块 | 职责 |
| --- | --- |
| [main_window.py](../ui/main_window.py) | `MainWindow(QMainWindow, BuildMixin, DebugMixin, ProjectLifecycleMixin, ModuleReferenceMixin)`：菜单/工具栏/停靠面板/代码页管理/诊断刷新（3109 行） |
| [project_lifecycle.py](../ui/project_lifecycle.py) | `open_project_path()`(#L148)、`new_project()`(#L280)、`new_project_from_template()`(#L283)、`open_project()`(#L386)、`save_project()`(#L398) |
| [build_mixin.py](../ui/build_mixin.py) | `build_cpp_project(operation)`(#L213) 及构建环境交互 |
| [debug_mixin.py](../ui/debug_mixin.py) | `run_project()`(#L209)、`start_without_debug()`(#L680) 及调试面板 |
| [module_reference_mixin.py](../ui/module_reference_mixin.py) | 模块引用新增/配置/启停/移除 |
| [main_window_protocol.py](../ui/main_window_protocol.py) | Mixin 依赖的宿主协议 |

编辑器族（核心）：

| 模块 | 职责 |
| --- | --- |
| [code_editor.py](../ui/code_editor.py) | 源码编辑器：高亮、折叠、流程线、悬停、补全锚点（3248 行） |
| [code_page.py](../ui/code_page.py) | 代码页容器与工具栏/状态联动（1424 行） |
| [structured_editor.py](../ui/structured_editor.py) | 结构化（易语言风格）表格编辑器（2157 行） |
| [table_view.py](../ui/table_view.py) | 表格视图绘制、行高、选区、编辑框定位（2340 行） |
| [table_code_editor.py](../ui/table_code_editor.py) | 可复用的表格模式代码编辑框（1764 行） |
| [table_code_page.py](../ui/table_code_page.py) / [table_code_view.py](../ui/table_code_view.py) / [table_models.py](../ui/table_models.py) | 表格代码页公共模块 / 只读数据表格 / 区段数据模型 |
| [declaration_file_page.py](../ui/declaration_file_page.py) / [dll_declaration_page.py](../ui/dll_declaration_page.py) / [constant_table_page.py](../ui/constant_table_page.py) | 独立声明文件页 / DLL 声明页 / 常量表页 |
| [completion.py](../ui/completion.py) / [completion_details.py](../ui/completion_details.py) / [class_completion.py](../ui/class_completion.py) / [inline_parameters.py](../ui/inline_parameters.py) / [call_argument_text.py](../ui/call_argument_text.py) | 智能补全视图、候选富文本、类成员候选、参数展开、参数字面量转换 |
| [flow_guides.py](../ui/flow_guides.py) / [flow_guide_renderer.py](../ui/flow_guide_renderer.py) / [conditional_guides.py](../ui/conditional_guides.py) | 流程线布局 / 绘制编排 / 条件分支跳转 |
| [source_line_map.py](../ui/source_line_map.py) / [editor_geometry.py](../ui/editor_geometry.py) / [editor_painting.py](../ui/editor_painting.py) / [editor_hover.py](../ui/editor_hover.py) / [line_formatting.py](../ui/line_formatting.py) / [text_metrics.py](../ui/text_metrics.py) / [text_ranges.py](../ui/text_ranges.py) / [text_input.py](../ui/text_input.py) / [type_block_viewport.py](../ui/type_block_viewport.py) / [table_background_selection.py](../ui/table_background_selection.py) | 行映射、几何、绘制、悬停、格式化、度量、范围、输入、视口调度、空白手势 |
| [themes.py](../ui/themes.py) / [icons.py](../ui/icons.py) / [font_controls.py](../ui/font_controls.py) | 浅色/暗色主题与样式表、图标、字体控件 |

窗体设计器：

| 模块 | 职责 |
| --- | --- |
| [form_designer.py](../ui/form_designer.py) | 设计画布、组件工具箱、拖放、选择/缩放/对齐、预览（3073 行） |
| [form_property_editor.py](../ui/form_property_editor.py) | 属性面板（按支持库元数据生成编辑器行，1118 行） |
| [form_menu_editor.py](../ui/form_menu_editor.py) | 窗体菜单项编辑 |
| [designer_controls.py](../ui/designer_controls.py) | 与运行态视觉一致的设计期预览控件（复选框/单选框/组合框/图片框/编辑框） |
| [extended_component_preview.py](../ui/extended_component_preview.py) | 扩展组件（表格/外形/影像）设计期预览与属性同步 |
| [designer_backend.py](../ui/designer_backend.py) | 原生设计宿主与 Qt 画布之间的异步桥接 |
| [dui_designer.py](../ui/dui_designer.py) / [win32_designer.py](../ui/win32_designer.py) | DUI / Win32 宿主适配与协议 |

面板与对话框：

| 模块 | 职责 |
| --- | --- |
| [panels.py](../ui/panels.py) | 底部输出/错误、属性、支持库等停靠面板集合（2241 行） |
| [solution_tree.py](../ui/solution_tree.py) | 解决方案树（程序集/子程序/窗体/模块/资源） |
| [breakpoint_panel.py](../ui/breakpoint_panel.py) / [diagnostic_panel.py](../ui/diagnostic_panel.py) / [diagnostic_links.py](../ui/diagnostic_links.py) | 断点列表、诊断列表、日志位置解析 |
| [options_dialog.py](../ui/options_dialog.py) / [build_environment_dialog.py](../ui/build_environment_dialog.py) / [project_dialogs.py](../ui/project_dialogs.py) / [project_template_dialog.py](../ui/project_template_dialog.py) / [new_code_file_dialog.py](../ui/new_code_file_dialog.py) / [module_code_view_dialog.py](../ui/module_code_view_dialog.py) | 设置、构建环境、项目对话框、模板选择、新建文件、模块只读视图 |
| [service_center.py](../ui/service_center.py) | 支持库中心 / 检查更新 / 意见反馈（异步请求 + 下载进度） |
| [startup_page.py](../ui/startup_page.py) | 欢迎页（最近项目、创建、打开） |
| [plugin_host.py](../ui/plugin_host.py) / [process_runner.py](../ui/process_runner.py) / [recovery_inputs.py](../ui/recovery_inputs.py) / [tree_widgets.py](../ui/tree_widgets.py) / [toolbar_controls.py](../ui/toolbar_controls.py) / [menu_actions.py](../ui/menu_actions.py) | 插件宿主适配、进程运行、草稿读取、树控件、工具栏、菜单动作 |
| [resource_editor.py](../ui/resource_editor.py) | 资源（图片/图标/光标等）索引编辑 |

### 3.9 `ide_api/`、`plugins/`

| 模块 | 职责 |
| --- | --- |
| [ide_api/contracts.py](../ide_api/contracts.py) | 插件与宿主之间的**版本化源码契约**（工作区读写、构建检查、诊断、变更审阅） |
| [plugins/manager.py](../plugins/manager.py) | 显式注册 + 延迟加载系统插件；不执行项目目录中的任意代码 |
| [plugins/ai_agent/plugin.py](../plugins/ai_agent/plugin.py) | AI Agent 插件生命周期入口，宿主只需提供 `WorkspaceHost` |
| [plugins/ai_agent/engine.py](../plugins/ai_agent/engine.py) | Agent 主循环：观察 → 工具调用 → 校验 → 产出待审阅变更 |
| [plugins/ai_agent/provider.py](../plugins/ai_agent/provider.py) / [provider_registry.py](../plugins/ai_agent/provider_registry.py) | Chat Completions 工具调用协议（JSON/SSE）、Provider 适配器注册 |
| [plugins/ai_agent/tools.py](../plugins/ai_agent/tools.py) / [external_tools.py](../plugins/ai_agent/external_tools.py) / [skills.py](../plugins/ai_agent/skills.py) | 工具白名单、MCP/外部工具授权与审计、版本化技能包 |
| [plugins/ai_agent/sessions.py](../plugins/ai_agent/sessions.py) / [transcript.py](../plugins/ai_agent/transcript.py) / [context.py](../plugins/ai_agent/context.py) | 会话存储（按项目隔离、原子写）/ 对话流 / 上下文整理 |
| [plugins/ai_agent/panel.py](../plugins/ai_agent/panel.py) / [web_panel.py](../plugins/ai_agent/web_panel.py) / [widgets.py](../plugins/ai_agent/widgets.py) / [theme.py](../plugins/ai_agent/theme.py) | Qt 面板 / WebEngine 展示层 / 展示控件 / 独立主题 |
| [plugins/ai_agent/credentials.py](../plugins/ai_agent/credentials.py) / [settings.py](../plugins/ai_agent/settings.py) / [usage.py](../plugins/ai_agent/usage.py) / [activity.py](../plugins/ai_agent/activity.py) / [compatibility.py](../plugins/ai_agent/compatibility.py) / [external_plugins.py](../plugins/ai_agent/external_plugins.py) | 系统凭据管理器存密钥、独立配置、用量元数据、活动事件、模型兼容性探测、第三方插件隔离 |

### 3.10 `services/` —— 应用服务（16 个模块）

| 模块 | 职责 |
| --- | --- |
| [build_service.py](../services/build_service.py) / [agent_build.py](../services/agent_build.py) | 构建服务封装 / Agent 候选程序只编译不启动 |
| [debug_service.py](../services/debug_service.py) | 调试会话封装与事件分发 |
| [project_service.py](../services/project_service.py) | 项目创建/打开/保存的高层用例 |
| [source_workspace.py](../services/source_workspace.py) | `SourceWorkspaceService`：把文档能力适配为隔离源码工作区，供 Agent 与后续插件共用 |
| [source_merge.py](../services/source_merge.py) | 变更块选择与保守三方文本合并 |
| [e_project_import.py](../services/e_project_import.py) / [e_module_import.py](../services/e_module_import.py) / [e_module_flow.py](../services/e_module_flow.py) | 易语言 `.e`/`.ec` 工程解包导入、模块并入、条件首行禁用标记识别 |
| [recovery_service.py](../services/recovery_service.py) / [diagnostics.py](../services/diagnostics.py) | 崩溃恢复 / 诊断契约与归一化 |
| [online_client.py](../services/online_client.py) / [release_versions.py](../services/release_versions.py) / [library_install.py](../services/library_install.py) | 在线请求（下载校验后替换）、版本匹配、支持库安装（只解包检查，不执行） |

### 3.11 `backend/` —— Node.js 服务

| 文件 | 职责 |
| --- | --- |
| [backend/src/api.ts](../backend/src/api.ts) | HTTP 接口路由 |
| [backend/src/packages.ts](../backend/src/packages.ts) | 支持库/包索引与下载 |
| [backend/src/builtins.ts](../backend/src/builtins.ts) | 内置资源清单 |
| [backend/src/store.ts](../backend/src/store.ts) | 数据持久化 |
| [backend/src/contracts.ts](../backend/src/contracts.ts) | 与 IDE 的接口契约类型 |

IDE 侧由 [services/online_client.py](../services/online_client.py) 与 [ui/service_center.py](../ui/service_center.py) 访问，默认连本机，部署方可统一配置地址。

---

## 4. 关键流程

### 4.1 打开工程

```
MainWindow.open_project_path(path)            ui/project_lifecycle.py#L148
  └─ ProjectDocument.load(path)               state/document.py
       ├─ storage.project_store  读 .suproj（含格式版本迁移）
       ├─ storage.source_serializer 读 .su（AST）
       ├─ ModuleLoader.discover(lib/) 装载支持库与 DUI 组件元数据
       └─ 断点/会话/构建配置归一化
  └─ 刷新解决方案树、代码页、属性面板、诊断
```

### 4.2 构建

```
BuildMixin.build_cpp_project()          ui/build_mixin.py#L213
  └─ BuildManager.build(program, root, config)     compiler/build_manager.py
       ├─ validate_calls()                          modules/call_validation.py
       ├─ _build_fingerprint() 命中 → 复用产物（L1）
       ├─ CppGenerator.generate()                   compiler/cpp_generator.py
       ├─ DuiProjectGenerator.generate() / Win32Generator   窗体/资源/事件路由
       ├─ _build_commands() → [clang++ -c | windres | llvm-ar | clang++ 链接]
       ├─ _run_compile() ThreadPoolExecutor 并行编译（sccache 仅包裹 -c）
       └─ _publish_compile_output() 发布 exe/lib/pdb/dll
```

三层缓存：**L1 顶层产物指纹复用**、**L2 `.o` 目标文件缓存（依据 `.d` 依赖）**、**L3 sccache 跨项目内容缓存**。

### 4.3 调试

```
DebugMixin.run_project()               ui/debug_mixin.py#L209
  └─ 构建 Debug 配置 → services/debug_transition.py 启动任务
       └─ MiDebuggerSession.start(exe, args, cwd, env, breakpoints)   debug/session.py
            └─ poll_events() → DebugEvent → ui/source_line_map.py 还原到表格行
```

### 4.4 窗体设计与事件绑定

```
FormCanvas 拖放 → FormEditor.add_component()            state/form_editor.py
FormPropertyEditor 改属性 → apply_form_property()        state/form_editor.py（模块级函数）
事件面板双击 → FormEditor.create_event_handler()         state/form_editor.py
  └─ 生成事件子程序（参数由 model/component_events.py 定义）
  └─ WindowComponent.events[event_key] = routine_id
构建时 → DuiProjectGenerator._event_targets() 生成 C++ 转发调用
```

---

## 5. 支持库体系

### 5.1 目录约定

| 目录 | 内容 |
| --- | --- |
| [lib/core_support/](../lib/core_support/) | 核心支持库：`include/*.h` 声明 + `src/*.cpp` 实现 + `lib/llvm-mingw/{Win32,x64}/*.a` |
| [lib/ext_support_1/](../lib/ext_support_1/) | 扩展支持库 1（网络/系统/JSON/进程等类模块） |
| [lib/dui_sdk/](../lib/dui_sdk/) | DUI 组件 SDK（`dui_component_sdk.h` 12.8 万字节，属性/方法/事件适配的中心实现） |
| [lib/dui_controls/](../lib/dui_controls/) | DUI 控件元数据头文件（32 个，每个 `@component` 一份） |
| [lib/win32_sdk/](../lib/win32_sdk/) / [lib/win32_controls/](../lib/win32_controls/) | 系统原生控件 SDK 与控件元数据 |
| [lib/testlib/](../lib/testlib/) | 最小测试库 |
| [支持库/](../支持库/) | **易语言官方参考文档**（GB18030 文本），作为接口对照的权威来源，不参与编译 |
| [templates/dui_component_library/](../templates/dui_component_library/) | 自定义 DUI 组件 SDK 模板（`my_component`） |

### 5.2 组件元数据来源链

```
lib/dui_controls/include/*.h        （@component / @name / SULANG_DUI_PROPERTY / _METHOD / _EVENT）
        │  modules/header_parser.py 解析注释与宏
        ▼
modules/component_header.py         （组装 ComponentDefinition：属性/方法/事件/DUI 适配）
        │  modules/loader.py 注册到 ModuleRegistry
        ▼
model/window_form.py                （component_definitions() 全局注册表）
        ├─ ui/form_designer.py 工具箱与画布
        ├─ ui/form_property_editor.py 属性网格
        ├─ state/form_editor.py 事件绑定
        └─ compiler/dui_generator.py XML + 事件路由
```

事件注册表在 [model/component_events.py](../model/component_events.py)：**只接受支持库头文件注册，不提供内置回退**，避免支持库缺失时显示不存在的事件；`ContextVar` 隔离用于测试。

### 5.3 `.sulib` 清单格式

`lib/dui_controls/dui_controls.sulib` 是 JSON（`manifest_version: 2`），关键字段：`id`、`name`、`version`、`abi`（`source`）、`kind`（`component`）、`capabilities`、`systems`、`toolchains`、`configurations`、`files`/`headers`、`sources`、`include_dirs`、`libraries`、`dependencies`、`component_mode`（`metadata`）。**属性/方法/事件不在 `.sulib` 内声明，而在头文件注释里**，`.sulib` 只负责装载与链接信息。

---

## 6. 运行方式

### 6.1 环境准备

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# 开发工具（ruff/mypy/pytest 等）
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

LLVM 工具链：将 [LLVM-MinGW 20261215 UCRT](https://github.com/mstorsjo/llvm-mingw/releases/tag/20261215) 的 x64 宿主包解压到 `tools/llvm`；Win32 调试需把 i686 宿主包的 `bin` 放到 `tools/llvm/debuggers/x86`。来源见 [tools/llvm-toolchain.json](../tools/llvm-toolchain.json)。

### 6.2 启动 IDE

```powershell
.\.venv\Scripts\python.exe app.py
# 直接打开工程并构建 / 调试 / 运行
.\.venv\Scripts\python.exe app.py "D:\项目\测试.suproj" --build
.\.venv\Scripts\python.exe app.py "D:\项目\测试.suproj" --debug
.\.venv\Scripts\python.exe app.py --open "D:\项目\测试.suproj" --run
```

### 6.3 命令行编译（`suc`）

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\suc.exe "D:\项目\测试.suproj" --release --x64 -o "D:\输出\测试.exe"
# 等价写法
.\.venv\Scripts\python.exe -m compiler.cli "D:\项目\测试.suproj"
```

### 6.4 原生 DUI 设计宿主

```powershell
.\.venv\Scripts\python.exe -B -m compiler.build_designer
```

### 6.5 质量校验

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy
.\.venv\Scripts\python.exe -m pytest                # 全量
.\.venv\Scripts\python.exe -m pytest tests\test_dui_component_contract.py
.\.venv\Scripts\python.exe -m pytest -m "not slow and not ui"
.\.venv\Scripts\python.exe -m pytest --cov --cov-report=term-missing
```

质量门禁（[pyproject.toml](../pyproject.toml)）：ruff `line-length=120`、目标 `py310`；mypy `check_untyped_defs=true` 且限制 `python_version="3.10"`；覆盖率源为 `model/state/storage/compiler/debug/modules/services`，CI 以 `--fail-under=60` 防回退。测试规模：96 个 `tests/test_*.py`，标记 `slow`/`ui`/`integration`。

### 6.6 后端服务

```powershell
npm --prefix backend ci
npm --prefix backend start
```

### 6.7 接口对照审计

```powershell
.\.venv\Scripts\python.exe -B tools\audit_dui_reference.py build\_audit\dui_reference.md
```

以 `支持库/界面组件支持库/*.txt` 为基准，逐项比对当前 DUI 注册接口的属性/方法/事件签名。

---

## 7. 测试布局

| 测试域 | 代表文件 | 覆盖内容 |
| --- | --- | --- |
| 组件契约 | [tests/test_dui_component_contract.py](../tests/test_dui_component_contract.py)（1479 行）、[test_dui_component_matrix.py](../tests/test_dui_component_matrix.py) | 属性/方法必须由 SDK 实现（L1162-L1181）、事件通知必须在 duilib/SDK 有发送点（L1184-L1210）、XML 创建模式合法（L1213）、删除项不得回归（L1231）、统一交互事件（L1244） |
| 编辑器 | test_structured_selection / test_table_grid_rendering / test_flow_guides / test_editor_line_layout | 表格选区、网格绘制、流程线、行布局 |
| 窗体设计 | test_form_design_flow / test_form_resize / test_designer_controls_preview / test_dui_designer | 拖放、缩放、预览一致性、原生宿主 |
| 构建 | test_build_cancellation / test_build_registry_isolation / test_standalone_executable / test_output_integrity | 取消、隔离、独立可执行文件、产物完整性 |
| 调试 | test_debug_lifecycle / test_debug_inspection / test_debug_transition / test_table_breakpoints | 会话生命周期、变量检查、断点绑定 |
| 导入/兼容 | test_e_project_import / test_e_module_import / test_e_source_compat | 易工程解包、模块并入、源码兼容 |
| Agent | test_agent_engine / test_agent_provider / test_agent_ui / test_agent_workspace | 引擎循环、Provider 协议、面板、工作区 |

---

## 8. 关键入口速查表

| 目的 | 位置 |
| --- | --- |
| 启动入口 | [app.py#L63](../app.py#L63) `main()` |
| CLI 入口 | [compiler/cli.py](../compiler/cli.py) `main()`；`[project.scripts] suc` |
| 打开工程 | [ui/project_lifecycle.py#L148](../ui/project_lifecycle.py#L148) |
| 保存工程 | [ui/project_lifecycle.py#L398](../ui/project_lifecycle.py#L398) |
| 构建 | [ui/build_mixin.py#L213](../ui/build_mixin.py#L213) → [compiler/build_manager.py](../compiler/build_manager.py) |
| 运行/调试 | [ui/debug_mixin.py#L209](../ui/debug_mixin.py#L209)、[#L680](../ui/debug_mixin.py#L680) |
| 编辑事务 | [state/document.py](../state/document.py) `ProjectDocument.commit()` |
| 组件注册表 | [model/window_form.py](../model/window_form.py) `component_definitions()` |
| 窗体模型 | [model/window_form.py#L603](../model/window_form.py#L603) `WindowForm` |
| 组件事件注册 | [model/component_events.py](../model/component_events.py) `register_event_definition()` |
| 窗体事件表 | [model/form_events.py](../model/form_events.py) `FORM_EVENT_DEFINITIONS` |
| 支持库装载 | [modules/loader.py](../modules/loader.py) `ModuleLoader.discover()` |
| 组件元数据解析 | [modules/header_parser.py](../modules/header_parser.py)、[modules/component_header.py](../modules/component_header.py) |
| DUI 代码生成 | [compiler/dui_generator.py](../compiler/dui_generator.py) `DuiProjectGenerator.generate()` |
| 调试会话 | [debug/session.py](../debug/session.py) `MiDebuggerSession` |
| 插件契约 | [ide_api/contracts.py](../ide_api/contracts.py) |

---

## 9. 已知边界

1. **窗口级能力极窄**：窗体模型只有 5 个属性（`resizable`/`minimize_button`/`maximize_button`/`start_centered`/`menu_items`），易语言「窗口」参考的 32 个属性与 23 个成员命令绝大多数未实现。
2. **DUI 与 Win32 双后端能力不对等**：`lib/win32_controls` 只有 23 个头文件且部分控件仅有声明（如 `common_controls.h` 仅 77 字节），Win32 后端组件覆盖面小于 DUI。
3. **属性声明受「必须由 SDK 实现」硬门禁约束**：不能仅为了让属性面板更丰富而声明属性，否则 [test_component_properties_are_implemented_by_sdk](../tests/test_dui_component_contract.py#L1162) 失败。
4. **组件事件不做内置回退**：支持库缺失时事件列表为空，这是刻意设计（[model/component_events.py#L39-L41](../model/component_events.py#L39-L41)）。
5. **原型阶段承诺有限**：README 明确不承诺完整易语言兼容与跨平台原生构建。

详细缺口与优先级见 [界面组件完整性检查报告](界面组件完整性检查报告.md)。
