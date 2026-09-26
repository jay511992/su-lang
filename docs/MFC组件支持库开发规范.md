# MFC 组件支持库开发规范

本文说明如何开发可被 SuLang IDE 自动识别的 MFC 组件支持库。支持库发布一个
`.sulib` 清单、带组件元数据的 C++ 头文件和用户自己的 MFC 实现。IDE 只负责设计器、
工具箱、属性事件元数据和宿主构建参数，不在内部重新封装第三方组件。

## 业务流程

```mermaid
flowchart LR
    A[扫描支持库目录] --> B[读取 .sulib]
    B --> C{声明组件能力?}
    C -- 否 --> D[按普通支持库处理]
    C -- 是 --> E[遍历 .sulib 的 headers]
    E --> F[解析组件类和紧贴声明的接口元数据]
    F --> G[注册当前组件表和事件表]
    G --> H[设计器工具箱显示组件]
    G --> I[设计器读取组件元数据]
    G --> J[宿主读取用户组件接口]
    J --> K[源码直接编译 静态库链接 DLL ABI 调用]
```

组件元数据扫描不会执行支持库 DLL 或脚本。只有 `component_mode=dynamic` 且需要原生预览时，
IDE 才按需加载声明的组件 DLL。头文件解析失败时只跳过错误文件并保留中文诊断。

用户从工具箱把自定义组件拖入窗体，或通过复制、粘贴和副本命令创建组件时，IDE 会根据
组件定义的所属支持库自动把该库及其依赖加入当前项目。已有但被禁用的引用会自动恢复启用，
设计工具栏中的支持库图标也可对当前选中组件手动执行同一加载流程。支持库重新扫描后，已打开
的设计页会立即刷新工具箱，无需关闭窗体设计器。

IDE 自带的标签、按钮、编辑框、复选框、单选框、组合框、列表框和图片框也使用相同机制，头文件位于
`lib/mfc_controls/include/`，支持库 ID 为 `sulang-mfc-controls`。核心代码只保留工具箱尺寸和名称占位，
不保存属性、方法或事件接口；正常启动扫描到内置支持库后，由头文件注册全部接口。

## 系统 MFC SDK

第三方组件统一依赖内置 `sulang-mfc-sdk`。SDK 位于 `lib/mfc_sdk/`，核心头文件是
`include/mfc_component_sdk.h`，提供：

- `sulang::mfc::ComponentControl<BaseControl>`：从 `CButton`、`CStatic`、`CWnd` 等 MFC 控件派生的基础模板；
- `set_property_json()`：源码、静态库和 DLL 共用的属性实现入口，头文件中的每个属性都必须由组件实现；
- `call_method_json()`：源码、静态库和 DLL 共用的方法实现入口，头文件中的每个方法都必须由组件实现；
- `set_event_sink()` / `emit_event()`：源码、静态库和 DLL 共用的事件上报接口，参数使用 JSON 数组；
- `EventArguments`：宿主按头文件参数顺序读取事件 JSON 的通用转换器；
- `SULANG_MFC_COMPONENT_API`：动态库导出宏；源码和静态库由宿主直接编译/链接；
- `SULANG_MFC_PROPERTY`、`SULANG_MFC_METHOD`、`SULANG_MFC_EVENT`：属性、方法和事件的
  空声明宏，供头文件解析器把中文元数据绑定到具体接口；
- `SuMfcComponentApiV1`：动态库设计期调用的稳定 C ABI；
- `SULANG_MFC_COMPONENT_SDK_VERSION`：用于条件编译的 SDK 版本值。

组件支持库在 `.sulib` 中声明依赖：

```json
"dependencies": [
  {"id": "sulang-mfc-sdk", "version": ">=4.0,<5.0"}
]
```

加入组件库时，IDE 会先解析并加入 SDK，再加入组件库。SDK 的 include 目录、编译宏和后续二进制依赖
会与组件库参数一起进入直接编译和 CMake 工程。组件模板位于
`templates/mfc_component_library/my_component/`，可复制到项目 `modules/` 目录开始开发。

模板发布前可直接校验，工具会自动从 IDE 内置 `lib` 找到系统 SDK：

```powershell
.\.venv\Scripts\python.exe tools\validate_support_library.py `
  templates\mfc_component_library\my_component\my_component.sulib --compiler cl.exe
```

组件依赖私有支持库时，可重复增加 `--dependency-dir`。解析顺序为目标所在模块目录、显式依赖目录、
用户模块目录、IDE 内置目录；待校验组件本身优先，便于在安装前检查升级版本。

## 开发、加载、调用和构建流程

```mermaid
flowchart TD
    A[复制组件支持库模板] --> B[继承系统 MFC SDK 基类]
    B --> C[编写头文件和源码]
    C --> D[填写 .sulib 与头文件元数据]
    D --> E[放入项目 modules / 用户 modules / IDE lib]
    E --> F[IDE 扫描 .sulib]
    F --> G[校验平台 工具链 文件和依赖版本]
    G --> H[按拓扑加载 sulang-mfc-sdk 和组件库]
    H --> I[解析组件 事件 属性 方法 Qt 预览 MFC 适配]
    I --> J[注册工具箱和属性事件接口]
    J --> K[用户拖入组件]
    K --> L[自动加入 SDK 与组件库项目引用]
    L --> M[生成组件头文件 include Create 和通用事件接收器]
    M --> N{发布模式}
    N -->|源码| O[组件 sources 与宿主工程一起编译]
    N -->|静态库| P[加入 include lib 和 .lib]
    N -->|DLL| Q[加入 import lib 并发布 runtime DLL]
    O --> R[MSVC MFC 链接]
    P --> R
    Q --> R
```

元数据扫描不会执行第三方 DLL。动态模式只在原生预览或运行期创建组件时按需加载声明的 DLL；
源码和静态模式只解析 `.sulib` 与头文件元数据。真正的组件 C++ 代码由 MSVC 编译或链接，
并在生成程序运行时由 MFC 创建和调用。
源码型支持库的 `sources` 会直接加入宿主工程，构建每次都会重新编译这些源码；IDE 不会把源码
转换成临时 DLL，也不会以 Qt 控件替代用户实现。

### 源码发布

适合开源组件和快速开发。清单填写 `component_mode: "source"`、`headers`、`sources` 和
`include_dirs`，`abi` 使用 `source`。IDE 会把源码直接加入宿主目标的源码列表，SDK 的头文件、
include 目录和编译宏一起传入 MSVC；源码改动后重新构建即可生效。

### 静态库发布

组件开发者先用相同 MSVC 工具集和 `/MT`、`/MTd` 运行库分别构建 Release、Debug `.lib`。清单填写
`include_dirs`、`library_dirs` 和 `libraries`，`abi` 使用 `msvc`。如 Debug、Release 库名不同，建议
发布两个配置限定的支持库版本，避免链接错误。

### DLL 发布

定义 `SULANG_MFC_COMPONENT_SHARED`，构建 DLL 时再定义 `SULANG_MFC_COMPONENT_BUILD`，并导出
`SuMfcGetComponentApi`。清单使用 `component_mode: "dynamic"` 和 `component_runtime` 指向 DLL，
同时填写导入库和 `runtime_files`；IDE 只在需要原生设计期预览时加载 DLL，宿主按导入库链接。

### 调用约定

设计器按头文件中的实际类声明成员类型，通过 `@mfc_create` 生成 `Create()`，然后调用组件继承的
`set_event_sink()`。组件自己处理 MFC 消息和通知，并通过 `emit_event(event_key, arguments_json)`
上报头文件声明的事件。`arguments_json` 必须是与参数顺序一致的 JSON 数组。组件属性值保存在项目模型中，
所有属性应用、方法执行、事件触发和事件参数采集都由支持库组件类完成。

### 失败隔离

- 清单、文件、依赖或版本错误：支持库不进入组件注册表，并输出中文诊断；
- 单个组件定义错误：只跳过该组件，继续加载同库其他组件；
- 重复组件 key：保留高优先级支持库，报告被忽略来源；
- 构建配置不兼容：在生成和编译前终止，不启动编译器；
- 源码、库或运行时文件缺失：构建失败且不发布旧产物的替代品。

## 目录结构

```text
my_mfc_widgets/
├─ my_mfc_widgets.sulib
├─ include/
│  └─ my_widgets.h
├─ lib/
│  └─ my_widgets.lib
├─ runtime/
│  └─ my_widgets.dll
└─ docs/
   └─ README.md
```

支持库目录名只能使用英文字母、数字、下划线和短横线，并放入项目
`modules/`、用户 `%USERPROFILE%/.sulang/modules/` 或 IDE `lib/` 目录。目录优先级和
普通支持库相同：项目版本覆盖用户版本，用户版本覆盖 IDE 内置版本。

## `.sulib` 清单

组件支持库可以继续使用 `kind=dynamic`，推荐用能力字段表达用途：

```json
{
  "id": "my-mfc-widgets",
  "name": "自定义 MFC 组件库",
  "version": "1.0.0",
  "manifest_version": 2,
  "kind": "dynamic",
  "capabilities": ["mfc_components"],
  "systems": ["windows-x64"],
  "toolchains": ["msvc"],
  "configurations": ["Debug", "Release"],
  "files": [
    "include/my_widgets.h",
    "lib/my_widgets.lib",
    "runtime/my_widgets.dll"
  ],
  "headers": ["include/my_widgets.h"],
  "include_dirs": ["include"],
  "library_dirs": ["lib"],
  "libraries": ["my_widgets"],
  "runtime_files": ["runtime/my_widgets.dll"]
}
```

字段说明：

- `capabilities`：能力数组。`mfc_components`、`mfc_component`、`components` 和
  `component_extension` 都表示组件扩展能力。
- `component_mode`：组件实现方式，明确写 `source`、`static` 或 `dynamic`。源码模式直接编译
  `sources`，静态模式直接链接 `libraries`，动态模式按 `component_runtime` 的 C ABI 加载。
- `kind`：仍可使用 `static`、`dynamic` 或 `module`；为了兼容旧插件，也接受
  `component` 和 `mfc_component`，两者按动态库引用处理。
- `systems`、`toolchains`、`configurations`：声明可用平台、工具链和配置。启动扫描时
  建立工具箱，构建时会按当前环境再次过滤不兼容组件。
- `headers`：组件支持库必须声明需要扫描的头文件；组件由类前元数据定义，接口由类内声明宏定义。
- `files`：必须包含头文件、源码、库文件和运行时文件，否则会产生诊断。

所有路径必须位于支持库目录内，不能使用绝对路径或 `..`。库名、编译宏和组件 MFC
样式会进行安全字符校验。

## 头文件组件接口格式

组件支持库不再使用 `components.json`。`.sulib` 的 `headers` 是组件发现入口，IDE 逐个扫描头文件中
紧贴类声明的 `@component` 元数据块，并扫描类体内紧贴接口声明宏的元数据。组件可以集中在一个
头文件，也可以每个组件使用独立头文件。

```cpp
// @component my_tree
// @name 自定义树控件
// @description 显示和选择树形数据
// @name_prefix 树控件
// @default_text ""
// @default_size 240 180
// @preview QTreeWidget "树控件"
// @mfc_create text
// @mfc_style WS_CHILD | WS_VISIBLE | WS_BORDER
class CMyTreeCtrl : public sulang::mfc::ComponentControl<CWnd> {
public:
    // @name 项目
    // @description 树控件显示的项目集合
    // @type 文本型数组
    // @default []
    SULANG_MFC_PROPERTY(items);

    // @name 清空
    // @description 清空全部项目
    SULANG_MFC_METHOD(clear);

    // @name 选择改变
    // @description 当前选择发生变化时触发
    // @param_name index 索引
    // @param_type index 整数型
    // @param index 当前项目索引
    // @param_name text 文本
    // @param_type text 文本型
    // @param text 当前项目文本
    SULANG_MFC_EVENT(selection_changed, index, text);
};
```

- `@component`：项目中保存的稳定英文组件 key，发布后不要修改。
- `@name`：IDE 显示的中文组件名称。
- `@description`：组件或接口的中文说明。
- `@name_prefix`：设计器自动生成“树控件1”时使用的中文前缀。
- `@default_text`：JSON 字符串形式的默认文本。
- `@default_size`：默认宽度和高度，范围为 1 到 4096。
- `@preview`：白名单 Qt 预览类和可选 JSON 字符串占位文本。
- `@mfc_create`：`text`、`plain` 或 `resource`。
- `@mfc_style`：创建 MFC 窗口时使用的安全样式表达式。
- `@mfc_event`：兼容需要生成 MFC 消息宏的组件，格式为“事件 key 消息宏 通知码”；通过 SDK
  `emit_event()` 主动上报事件的组件无需填写。

C++ 类名直接从实际 `class` 声明读取，生成代码使用的 include 路径由 `.sulib.headers` 和
`include_dirs` 推导，因此不再重复填写类名或头文件路径。单个头文件解析失败时只跳过该文件中的组件，
其他头文件仍会继续加载。

## 头文件接口声明

组件类沿用普通支持库“元数据紧贴声明”的规则。类级元数据只描述组件本身；属性、方法和事件的
元数据必须写在对应声明宏前。英文 key 用于项目持久化和 C++ 调用，IDE 显示头文件声明的中文信息：

```cpp
// @component sample_button
// @name 示例按钮
// @description 示例组件
class CSuSampleButton final : public sulang::mfc::ComponentControl<CButton> {
public:
    // @name 强调色
    // @description 按钮强调色
    // @group 外观
    // @type 文本型
    // @default "#0078d7"
    SULANG_MFC_PROPERTY(accent);

    // @name 设置强调色
    // @description 修改按钮强调色
    // @group 方法
    // @param_name value 颜色
    // @param_type value 文本型
    // @param value 新颜色
    // @return_name 是否成功
    // @return_type 逻辑型
    SULANG_MFC_METHOD(set_accent, value);

    // @name 被激活
    // @description 用户激活按钮时触发
    // @group 事件
    // @param_name sender 发送者
    // @param_type sender 文本型
    // @param sender 触发事件的组件
    SULANG_MFC_EVENT(sample_activated, sender);
};
```

- `@component` 后填写稳定英文组件 `key`；
- `@name` 是组件类中文名称；
- `@group` 由支持库定义接口在属性面板中的中文分组。未声明时，属性默认进入“基本”，方法默认进入
  “方法”，事件默认进入“事件”。建议字体、字号、加粗、斜体、下划线、文字颜色、背景颜色和对齐方式
  统一使用“字体”组；
- `SULANG_MFC_PROPERTY(key)` 声明属性，使用 `@type` 描述中文类型，使用 `@default` 声明合法
  JSON 默认值；
- 可显示文字的组件建议统一声明 `font_family`（中文名“字体”，字体型）、`font_size`
  （中文名“字号”，整数型）、`font_bold`、`font_italic`、`font_underline`（逻辑型）、
  `text_color` 与 `background_color`（颜色型）属性。字体型在 IDE 中使用不可手输的字体选择器，
  颜色型使用系统颜色选择器；加粗、斜体、下划线和对齐方式在 IDE 中使用图标按钮。支持库必须持有实际
  `CFont` 与 `CBrush` 对象，并在
  `set_property_json()` 中应用字体和颜色；不能把临时 GDI 对象交给控件后立即销毁；
- `SULANG_MFC_METHOD(key, ...)` 声明方法，宏参数中方法 key 后的参数 key 按顺序对应
  `@param_name`、`@param_type` 和 `@param`；可用 `@return_name`、`@return_type` 声明返回信息；
- `SULANG_MFC_EVENT(key, ...)` 声明事件，参数规则与方法相同；
- IDE 中每个事件只能绑定一个处理函数。事件行只读显示“未绑定”或当前函数，双击未绑定事件会
  自动创建并绑定函数，双击已绑定事件会打开原函数，不提供任意函数下拉切换；
- `@param_by_ref 参数key true` 和 `@param_array 参数key true` 可分别声明引用参数和数组参数；
- 元数据块必须紧贴其类或声明宏，空行、普通成员或其他声明会终止绑定；
- IDE 调用和工程文件仍保存稳定英文 key，修改中文名称不会破坏已有项目。
- 头文件只声明组件运行时确实支持的属性。IDE、项目默认值和生成器均以声明为准；控件无法应用的
  属性不要为了界面统一而占位声明。旧项目残留但支持库已删除的属性不会显示，也不会进入生成代码。

三个 `SULANG_MFC_*` 宏由系统 SDK 定义为空宏，不产生 C++ 成员，也不改变支持库实现方式。组件仍在
`set_property_json()`、`call_method_json()` 和消息处理代码中实现实际功能。普通支持库的常量、函数、
类型继续使用原有元数据规则；两类解析互不替代，均只读取 UTF-8 头文件而不执行用户代码。

## Qt 预览适配器

`@preview` 声明的 Qt 类仅用于设计期显示，IDE 只允许白名单控件：`QTreeWidget`、`QTableWidget`、
`QSpinBox` 和 `QSlider`。未列入白名单或未声明预览时显示通用标签，不执行外部工厂代码。
`@preview` 后的 JSON 字符串用于通用标签中的提示文本。

如果组件需要真实交互，应先在 IDE 中增加安全的 Qt 预览工厂，再扩展白名单；头文件元数据
不允许导入任意 Python 模块。

## MFC 适配器

类声明和 `@mfc_*` 元数据用于生成器，不会加载 DLL 来反射类型：

- C++ 类型名：直接读取实际 `class` 声明，例如 `CMyTreeCtrl`。
- include 路径：由 `.sulib.headers` 相对 `include_dirs` 自动推导。
- `@mfc_create`：`text` 生成 `Create(text, style, rect, parent, id)`；`plain` 生成
  `Create(style, rect, parent, id)`；`resource` 目前按无文本创建处理，适合资源驱动控件。
- `@mfc_style`：MFC 窗口样式表达式，例如 `WS_CHILD | WS_VISIBLE | WS_BORDER`。
- 组件应优先在自身消息映射中调用 `emit_event()`；只有确需生成器写入消息宏时才声明 `@mfc_event`。

未声明有效组件类或 `@mfc_style` 时，组件仍可在设计器中显示，但 MFC 构建会明确失败，
不会回退为 IDE 内置控件或猜测消息通知。需要发布可编译组件时，必须提供完整 MFC 适配器和头文件。

## 事件、方法和属性接口

属性、方法和事件均由支持库声明并实现：

- `properties` 中的 key 必须由组件类的 `set_property_json(name, value_json)` 处理；
- `methods` 中的 key 必须由组件类的 `call_method_json(name, arguments_json, result, size)` 处理；
- `events` 中的 key 必须同时声明参数，组件源码负责捕获 MFC 通知，并通过 `emit_event()` 上报
  事件 key 和 JSON 参数数组；
- 源码和静态模式由生成的宿主直接调用组件类虚接口，动态模式通过 `SuMfcComponentApiV1` 转发到
  同一实现语义。

IDE 只保存布局坐标、尺寸、组件实例名称、属性值和事件绑定关系。属性如何修改控件、方法执行什么
动作、事件何时触发都属于支持库实现。未在头文件声明的接口不会出现在支持库树或属性页，也不会进入
生成代码。

组件事件绑定仍由窗体模型保存：

```text
组件.events[事件 key] = 子程序 ID
```

双击设计器组件会自动创建 `事件_组件名称_被双击` 形式的处理函数；自定义事件使用事件定义
中的显示名拼接函数名。生成器只按头文件参数顺序和类型读取 JSON 数组，不按事件名称读取控件状态。
组件开发者必须上报完整参数，并在新版本中保持参数数量、顺序和类型稳定。
发布新版本增加接口时应保持已有 key 和参数顺序兼容。

## 依赖和加载失败处理

组件支持库沿用普通支持库的依赖、版本、平台和工具链约束。加入项目时会先按依赖拓扑顺序
验证所有清单；构建前再次检查当前 MSVC/MFC 环境。常见诊断包括：

- 组件支持库没有声明头文件，或头文件中没有 `@component`；
- 组件 key 重复或不合法；
- MFC 类型名、通知码或样式包含不安全字符；
- 目标平台、工具链或配置不兼容；
- 组件 key 与内置组件或高优先级支持库重复。

重复 key 永远保留高优先级来源，低优先级组件不会覆盖已有定义。一个坏头文件不会阻止其他
头文件中的组件加载。

## 最小发布检查

在项目根目录执行专项测试和静态检查：

```powershell
.venv\Scripts\python.exe -m pytest tests/test_support_library_tree.py tests/test_core_support_library.py -q
.venv\Scripts\python.exe -m ruff check model modules compiler ui
.venv\Scripts\python.exe -m compileall model modules compiler ui
```

确认 `.sulib` 的 `files` 覆盖所有实际发布文件，使用 MSVC 编译一个包含自定义控件的最小
MFC 项目，并在 IDE 中验证工具箱、拖放、属性和事件生成结果。
