# SuLang 工程架构

## 分层

```text
ui/          Qt 界面、表格编辑器、停靠窗口和用户交互
state/       文档生命周期、事务提交、撤销重做和源码同步
model/       稳定 ID 的 AST、数据类型、构建配置和校验器
 storage/     .su/.suproj 文本序列化、路径和用户历史
converter/   源码解析到 AST，再到生成工程的转换边界
compiler/    C++ 生成、直接编译、工具链连接器和导出
modules/     C++ 支持库清单、发现、依赖解析和注册
tests/       模型、存储、转换、构建和 Qt 回归测试
```

## 依赖方向

业务数据只能向下依赖：`ui → state → model/storage`，转换和编译层读取 `model`，不得引用 Qt 控件。`Program` 不保存窗口对象、进程对象或模块加载器实例；插件和 AI 功能应通过稳定 AST、诊断和命令接口接入。

## 文件权威关系

- `.su`：单代码文件的纯文本源码，是代码内容的权威来源；声明使用常规 C++ 风格并解析到统一 AST。
- `.suproj`：工程清单、稳定 ID、构建配置和模块引用。
- `.sulib`：C++ 支持库模块清单；旧 `.sumod` 和 `eide-module.json` 仅兼容读取。
- `.sulang/generated/cpp/`：转换产物，不应手工编辑；修改 `.su` 后重新生成。
- `~/.sulang/recent-projects.json`：用户级最近项目，不属于工程数据。

## 扩展入口

- 新语法：在 `converter` 增加解析/规范化/输出阶段，不把规则写进 Qt 控件。
- 新流程命令：在 `modules/flow_commands.py` 注册稳定 key、显示名、别名、头尾配对、表格隐藏策略和
  `FlowPaintType`。布局行只保存 key 与绘制类型，Qt 绘制器不比较中文命令文字；修改命令名称时应
  保持 key 不变，并同步语法说明和候选文案。
- 转换入口：`SourceConverter.convert_code_file()` 和代码页通过 `CppGenerator.generate_code_file()` 只在内存中生成当前 `.su`，使用可读源码名称；`BuildManager` 在编译和调试阶段调用完整生成入口写出全部 C++ 中间文件。项目构建配置 `hash_build_symbols` 默认开启，开启时按稳定节点 ID 哈希程序集、类型、函数、参数、全局变量和局部变量名称，关闭时使用可读名称。两条路径复用流程转换、表达式处理和头文件检测规则，仅在明确的符号命名策略上区分用途。支持库导出符号、C++ 嵌入内容和结构成员名称保持其调用约定，不参与内部节点哈希。
- C++ 声明：`SourceSerializer` 负责 `namespace`、函数、参数、变量和 `struct/class` 的文本往返，表格编辑器不直接解析文本。
- 新编译器：实现 `CompilerConnector` 兼容接口，保留 `BuildPlan` 和诊断格式。
- 新支持库：提供任意名称的 `.sulib` 清单，由 `ModuleLoader` 发现并注册。发现优先级为“项目 > 用户 > 内置”，同 ID 保留高优先级来源。清单中的 `include_dirs`、`library_dirs`、`libraries`、`compile_definitions`、`headers`、`sources` 和 `dependencies` 会在工程引用后参与头文件解析、代码补全和直接编译/CMake 构建；支持库可放在 IDE `lib/`、项目 `modules/` 或用户 `.sulang/modules/` 目录。项目候选只包含当前项目已启用的稳定 `module_id` 引用。
- 新插件：通过稳定节点 ID、命令服务和事件接口访问工程，不直接修改控件内部状态。

## 表格正文编辑边界

表格代码页面只使用一条生产链：`StructuredCodeEditor` 负责页面组合和共享行号，
`PlainBodyEditor` 只负责子程序读写及语句 ID 映射，`TableCodeEditor` 负责表格按键、逻辑缩进、
结构行隐藏和流程头校验，通用 `CodeEditor` 负责文本编辑、流程布局和绘制。新调用方应直接复用
`TableCodeEditor`，不要在页面或数据适配层复制按键和流程绘制规则。

`storage.atomic_file.atomic_write_text()` 是低层文本文件的统一原子写入口；项目级多文件保存继续由
`ProjectDocument` 的暂存、发布和回滚事务负责。两者分别处理单文件替换与多文件一致性，不能相互替代。

## MFC 窗体设计与转换边界

窗口项目通过项目元数据 `ui_framework=mfc` 明确选择 MFC，不能通过项目名称或 `subsystem=windows`
推断。普通控制台和已有 Win32 项目仍使用原转换及 MinGW 构建路径；MFC 项目必须使用 MSVC 和已安装
的 MFC 组件。

- `model/window_form.py` 是窗体和组件实例的稳定模型，包含组件 ID、支持库类型 key、名称、几何、父子关系、
  Z 顺序、支持库属性值和事件目标。窗体写入 `.suproj` 的 `forms` 区段，不进入 `.su` 正文。
- `state/form_editor.py` 是设计器唯一写入口；拖入、移动、缩放、属性修改、复制和删除均提交
  `ProjectDocument` 事务，因此与代码编辑共用撤销、重做、脏状态和保存检查点。
- `model/component_events.py` 只保存支持库头文件注册的事件显示名称和参数，不包含 IDE 内置事件接口，
  属性面板、事件创建和 MFC 包装器共享同一份注册结果。
- 组件接口通过 `register_component_definition()` 和 `register_event_definition()` 扩展，定义可同时
  声明 `events`、`methods`、`properties`、Qt 预览和 MFC 适配器。`modules/component_header.py`
  只解析 `.sulib.headers` 中的类级元数据和类内接口声明宏，`ModuleLoader` 发现支持库后自动识别 `capabilities` 中的
  `mfc_components`（也兼容 `kind=component`），并注册组件和事件。项目切换时会先恢复内置注册表，
  因此不会残留上一个项目的私有组件。自定义组件缺少专用预览时使用白名单标签回退；缺少 MFC 类型或
  创建样式时构建直接失败，不由 IDE 猜测组件实现。
- `ui/form_designer.py` 只负责 Qt 设计期预览和交互，不生成 C++ 文本。组件工具箱和画布使用稳定
  `kind`，显示名称可以后续调整而不破坏项目文件。
- `compiler/mfc_generator.py` 在通用 `CppGenerator` 结果上增加 `CWinApp`、`CFrameWnd`、控件创建、
  通用事件接收器、`resource.h` 和 `.rc`。它只使用头文件解析出的组件类、include、MFC 样式、
  属性/方法虚接口与事件参数，不包含具体组件接口实现。支持库、流程 AST、符号哈希和 `_启动子程序`
  仍复用通用转换链。完整清单和接口约束见 `docs/MFC_COMPONENT_SUPPORT_LIBRARY.md`。
- `compiler.environment.detect_msvc_environment()` 通过当前开发人员环境或 `vswhere`/`vcvarsall.bat`
  定位 MSVC，并以 `afxwin.h` 验证 MFC 组件。直接构建使用 `cl.exe`/`rc.exe`；缺少工作负载时返回中文诊断，
  不回退到 MinGW。
- 调试服务按目标工具链选择 GDB/MI 或 CDB。MinGW 使用 GDB/MI，MFC/MSVC 使用 `tools/msvc` 中的
  CDB 读取 PDB；两种后端共享断点、源码映射和调试 UI。

## 可维护性审查记录

### 审查结论

当前项目已经形成 `ui`、`state`、`model`、`storage`、`converter`、`compiler`、`modules` 和 `services` 等目录分层，但实际业务边界仍有集中化倾向。主要维护风险集中在以下三个中心对象：

- `ui/main_window.py` 同时编排界面、项目生命周期、模块注册、构建和调试。
- `state/document.py` 同时处理 AST 状态、撤销重做、持久化、源码同步、格式迁移和断点兼容。
- `compiler/build_manager.py` 与 `compiler/connector.py` 同时保留工具链执行抽象，真实构建路径未完全统一。

这些问题暂不影响现有功能，但会增加新编译器、多项目工作区、插件和非 Qt 调用方的接入成本。

### 已实施的改进

- `BuildManager.build()` 已实现真正的 `dry_run`：预演只返回构建计划，不生成、删除文件或启动编译器；未知操作也会在文件操作前拒绝。
- 构建完成结果改用明确的 `ConnectorResult` 数据类，不再通过动态匿名类型伪造结果。
- GDB 调试路径转换已抽取为共享私有方法，减少调试器路径和断点路径规则漂移。
- 支持库符号解析改为统一入口，仅捕获预期的文件/解析错误，并在树和详情页显示失败原因。
- `storage.__all__` 已恢复为单一、完整的公共 API 声明。
- `BuildService` 和构建入口补充了函数级契约注释；Coverage 配置纳入 `services`。
- 新增构建预演、clean 预演和非法操作测试，覆盖构建副作用边界。

### 后续重构建议

按风险优先级推进，不建议一次性重写现有核心模块：

1. 让 `MainWindow` 通过 `ProjectService`、`BuildService` 和后续 `DebugService` 调用应用用例，逐步移除对底层存储和构建对象的直接操作。
2. 用显式控制器或协议替换 `BuildMixin`、`DebugMixin` 对 `ui.main_window` 的反向模块依赖，减少隐式 `self` 属性。
3. 收敛 `BuildManager` 与 `CompilerConnector`：由构建管理器编排，由后端/连接器负责进程执行、超时和诊断解析。
4. 将 `ProjectDocument` 的持久化、源码文件协调、格式迁移和断点绑定拆成可注入服务，同时保留现有事务提交接口。
5. 按格式拆分 `SourceSerializer`，并统一转换、编译和 UI 使用的诊断数据结构。
6. 将模块引用解析为不可变的解析结果，统一提供拓扑排序、include、库目录、链接库和编译宏，避免 UI 注册表和构建 flags 各自推导。
7. 为构建、调试、进程执行和项目服务补充隔离外部进程/文件系统的单元测试，并在 CI 中统一使用 `pyproject.toml` 的依赖声明。

### MainWindow 与构建服务重构记录

本次重构将 UI 到编译器的调用边界收敛为：

```text
MainWindow / BuildMixin / DebugMixin
                ↓
          BuildService
                ↓
          BuildManager
```

具体变化：

- `MainWindow` 不再实例化或持有 `BuildManager`，改为持有 `BuildService`。
- 构建线程接收 `BuildService`，不再直接依赖底层构建管理器。
- C++ 生成、构建、可执行文件路径解析和启动目标解析统一经由 `BuildService`。
- `BuildMixin`、`DebugMixin` 不再通过 `from ui import main_window as _mw` 访问构建和调试类型，消除了该方向的 UI 模块反向依赖。
- `BuildService` 增加 `generate()`、`executable_path()` 和 `launch_executable()` 适配方法，保持现有功能不变，同时为后续异步任务和 DebugService 拆分提供稳定入口。

本次没有删除 `BuildManager`。它仍是编译器层的具体实现，便于独立测试和后续替换为不同构建后端。后续可以继续把工具链检测和构建任务生命周期从 `BuildMixin` 移入服务层，最终让 UI 只处理 Qt 状态展示和用户交互。

### BuildService 第二阶段重构

第二阶段继续收缩 UI 与编译器实现之间的边界：

- 工具链配置解析由 `BuildService.effective_configuration()` 统一处理。
- 环境诊断由 `BuildService.environment_report()` 统一提供。
- 自动托管工具链完整性检查由 `BuildService.inspect_toolchain()` 统一处理。
- `BuildMixin` 不再直接导入 `compiler.environment`，只负责打开配置对话框、展示诊断和响应用户操作。
- `BuildService` 保留可注入的 `BuildManager`，因此底层构建后端仍可在测试和后续多后端扩展中替换。
- 构建线程继续通过服务层执行，并由服务层记录任务状态。

### ProjectService 第三阶段重构

项目生命周期入口进一步从 `MainWindow` 下沉到 `ProjectService`：

- 项目创建、项目文件打开和源码文件打开统一由服务层提供。
- `.su`、旧版 `.e` 源码到项目路径的转换复用 `project_formats` 的单一规则。
- 源码打开使用可注入的 `SourceSerializer`，项目文件打开保留 `ProjectDocument.load()` 的既有加载流程。
- 自动保存、恢复和清理通过可注入的 `RecoveryService` 转发，便于隔离文件系统并进行单元测试。
- `ProjectDocument` 维护独立的磁盘保存检查点，撤销和重做据此计算修改状态；恢复副本使用
  完整项目格式和唯一临时文件原子替换，项目另存时同时清理原路径恢复副本。
- 代码文件创建、重命名和移动统一使用 POSIX 清单路径，文档层集中校验越界、非法字符、
  Windows 保留设备名及大小写重名；移动事务保留稳定 ID、程序集引用和断点，只更新项目
  关系，不在编辑事务中直接操作旧磁盘源码。
- 多文件保存先暂存全部目标，稳定排序后发布并最后替换清单；每个旧目标移入备份后立即
  登记回滚。发布失败会继续恢复全部目标，回滚不完整时保留恢复材料且不覆盖主异常。
- `ProjectStore` 明确区分旧版完整项目与当前清单：无包装旧项目迁移到当前 schema，当前
  清单缺少必需区段时拒绝加载，避免损坏输入静默变成空项目。
- `MainWindow` 仅负责文件存在性检查、未保存确认、恢复提示、模块注册和界面刷新；新建模板项目也通过服务创建完整文档，避免绕过文档初始化。

当前项目生命周期边界为：

```text
Qt 交互与项目状态展示
          ↓
      MainWindow
          ↓
    ProjectService
       ├── create
       ├── open
       ├── save
       └── recovery operations
          ↓
    ProjectDocument
```

当前边界变为：

```text
Qt 交互与结果展示
        ↓
    BuildMixin
        ↓
    BuildService
        ├── 配置解析
        ├── 环境诊断
        ├── 工具链检查
        └── 构建任务生命周期
                ↓
          BuildManager
                ↓
        C++ 生成与编译后端
```

后续可以继续将构建配置持久化和取消任务语义纳入服务层，并为 `BuildTask` 引入明确的状态枚举；当前保留字符串状态以兼容已有 UI 状态判断。

- `DebugService` 是纯 Python 的调试边界：负责构造 `DebugTarget`/`RunTarget`、解析工具和工作目录、维护 `SourceMap` 与源断点编号映射，并通过可注入会话工厂和普通进程委托连接外部进程；Qt 定时器、输出展示和页面导航仍由 UI 负责。
- `ui/text_input.py`、`ui/text_ranges.py` 和 `ui/editor_geometry.py` 分别承载纯文本输入、
  标识符/选择范围及流程装饰几何公式；`CodeEditor` 保留 Qt 光标、事件、布局状态、裁剪和
  绘制编排，使关键规则无需创建控件即可测试。


- `python -m pytest -q`：100 个测试通过。
- `python -m ruff check ...`：修改涉及文件全部通过。
- `python -m compileall -q compiler debug services storage ui tests`：通过。
- `git diff --check`：通过。

## 修改流程

1. 先修改 `model` 数据结构和 schema 迁移。
2. 再通过 `state` 增加校验、事务和历史记录。
3. 更新 `storage` 文本序列化。
4. 实现转换/构建层的纯 Python 能力。
5. 最后在 `ui` 接入操作和诊断显示。
6. 为往返、错误、迁移和 Qt 交互补充测试。
