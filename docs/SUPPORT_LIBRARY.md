# SuLang 支持库规范（`.sulib`）

支持库由清单、头文件、可选源码或二进制库及运行时文件组成。IDE 同时扫描以下目录，优先级从高到低为：

需要开发可拖拽的 MFC 控件时，在 `.sulib` 中声明 `capabilities: ["mfc_components"]`，并在
`headers` 指定的 C++ 头文件中声明组件元数据。Qt 预览、MFC 生成适配器及事件接口
请参阅 [MFC 组件支持库开发规范](MFC_COMPONENT_SUPPORT_LIBRARY.md)。

组件开发者可依赖内置 `sulang-mfc-sdk`，使用系统 MFC 基类、通知辅助接口和导出宏。IDE 在加入组件库时
按依赖拓扑自动加入 SDK，并把 SDK 与组件库的 include、源码、库、宏和运行时文件传给生成与构建链。
组件库用 `component_mode` 明确实现方式：`source` 的 `sources` 直接加入宿主目标并随项目构建，
`static` 链接用户发布的 `.lib`，`dynamic` 通过 `SuMfcComponentApiV1` 加载用户 DLL。IDE 不会把源码型
组件预编译成缓存 DLL。组件属性、方法和事件必须在头文件中声明并由支持库实现；IDE 仅保存
属性值和事件绑定，并通过统一接口调用。事件由组件通过 SDK 上报 key 和 JSON 参数，IDE 不根据组件类型
补充接口、捕获 MFC 通知或读取控件状态。
组件类使用紧贴类声明的 `@component`、`@name` 元数据；属性、方法和事件分别使用 SDK 提供的
`SULANG_MFC_PROPERTY`、`SULANG_MFC_METHOD`、`SULANG_MFC_EVENT` 声明宏，并在各自宏前通过
`@name`、`@description`、`@type`、`@default`、`@param_*` 标记中文接口信息。规则与普通支持库
函数的元数据紧贴声明方式一致；英文 key 始终作为稳定调用标识。

```text
<项目目录>/modules/
%USERPROFILE%/.sulang/modules/
<IDE目录>/lib/
<IDE目录>/modules/
```

相同 `id` 只加载优先级最高的清单，错误列表会同时显示保留来源和被忽略来源。项目切换时会重新发现支持库，旧项目的私有库不会残留到新项目。

每个支持库目录必须使用英文名称。IDE 只读取目录内按文件名排序后的第一个 `.sulib` 文件；旧版 `.sumod` 和 `eide-module.json` 仅用于兼容读取。

## 头文件元数据规则

支持库的中文信息写在 C/C++ 头文件中，并且必须紧贴它描述的声明。常量、函数、类型和 MFC 组件接口
分别保存自己的元数据块，不在文件头集中维护接口列表。空行会结束待绑定元数据，避免说明误用到后续声明。

```cpp
// @name 默认数量
// @description 默认项目数量
#define DEFAULT_COUNT 8

// @name 两数相加
// @description 将两个整数相加
// @param_name left 左值
// @param_type left 整数型
// @param left 左操作数
// @param_name right 右值
// @param_type right 整数型
// @param right 右操作数
// @return_name 计算结果
// @return_type 整数型
int SuAdd(int left, int right);

// @name 坐标点
// @description 二维坐标结构
struct SuPoint {
    int x;
    int y;
};
```

普通支持库当前支持 `@name`、`@description`、`@remark`、`@param_name`、`@param_type`、`@param`、
`@return_name` 和 `@return_type`。MFC 组件类及属性、方法、事件使用同一绑定原则，具体声明宏和示例见
[MFC 组件支持库开发规范](MFC_COMPONENT_SUPPORT_LIBRARY.md)。

```text
lib/
└─ netcore/
   ├─ netcore.sulib
   ├─ include/
   │  └─ netcore.h
   ├─ src/
   │  └─ netcore.cpp
   ├─ lib/
   │  └─ libnetcore.dll.a
   └─ runtime/
      └─ netcore.dll
```

## 清单示例

```json
{
  "id": "netcore",
  "name": "网络核心库",
  "version": "1.2.0",
  "manifest_version": 2,
  "api_version": "1.0.0",
  "ide_version": ">=0.1,<1.0",
  "abi": "c",
  "author": "SuLang Team",
  "homepage": "https://example.invalid/netcore",
  "description": "提供 TCP 和 HTTP 基础能力。",
  "kind": "dynamic",
  "systems": ["windows-x64", "windows-x86"],
  "toolchains": ["msvc", "mingw"],
  "configurations": ["Debug", "Release"],
  "files": [
    "include/netcore.h",
    "src/netcore.cpp",
    "lib/libnetcore.dll.a",
    "runtime/netcore.dll"
  ],
  "headers": ["include/netcore.h"],
  "sources": ["src/netcore.cpp"],
  "include_dirs": ["include"],
  "library_dirs": ["lib"],
  "libraries": ["netcore"],
  "runtime_files": ["runtime/netcore.dll"],
  "compile_definitions": ["SULANG_NETCORE=1"],
  "dependencies": [
    {"id": "base", "version": ">=1.2,<2.0"}
  ],
  "documentation": "docs/README.md"
}
```

字段说明：

- `id`：稳定标识，只允许字母、数字、下划线和短横线，必须以字母开头。
- `name`：界面显示名称，可以使用中文；写入项目引用时会转换为合法标识符。
- `version`：支持库版本，加入项目后同时记录为 `module_version`。
- `manifest_version`：清单结构版本；当前支持 `1` 和 `2`，新清单建议使用 `2`。
- `api_version`：支持库清单/API 契约版本。IDE 拒绝主版本不一致或高于自身能力的版本。
- `ide_version`：IDE 版本范围，支持 `>=1.2,<2.0`、`~=1.4` 和 `==1.5.*` 等写法。
- `abi`：二进制 ABI，可写 `source`、`c`、`msvc` 或 `itanium`。源码库优先使用 `source`，稳定 C 导出层使用 `c`。
- `author`、`homepage`：作者和项目主页。
- `description` / `documentation`：简介和文档路径或说明文本。
- `kind`：`static`、`dynamic` 或 `module`，分别映射为独立的项目引用类型；兼容的
  `component`/`mfc_component` 按动态库处理。
- `capabilities`：支持库能力数组。声明 `mfc_components` 后，IDE 会遍历 `headers`，并自动注册
  组件、事件、方法和属性。
- `systems`：支持的平台标识，例如 `windows-x64`、`windows-x86`、`linux-arm64` 或 `native`。
- `toolchains`：允许的工具链，可写 `msvc`、`mingw`、`gcc`、`clang`；留空表示不限制。
- `configurations`：允许的构建配置，可写 `Debug`、`Release`、`RelWithDebInfo`、`MinSizeRel`；留空表示不限制。
- `files`：需要分发和校验的全部文件，必须包含已声明的头文件、源码、运行时文件和显式库文件。
- `headers`：用于生成 include 和解析代码候选的头文件。
- `sources`：直接加入当前目标的 `.c`、`.cc`、`.cpp` 或 `.cxx` 源码。
- `include_dirs`：编译器头文件搜索目录。
- `library_dirs`：编译器库文件搜索目录。
- `libraries`：安全的普通库名或库文件相对路径。
- `runtime_files`：构建成功后复制到输出目录的 DLL 或共享库文件。
- `compile_definitions`：编译宏定义，可写 `NAME` 或 `NAME=VALUE`。
- `dependencies`：其他支持库依赖。旧字符串 ID 继续兼容；对象格式可通过 `version` 声明版本范围，加入项目前按拓扑顺序统一验证。
- `symbol_index`：可选的预生成 JSON 符号索引路径。存在时 IDE 优先读取索引，不再实时解析头文件。

所有文件路径必须位于支持库目录内，不能使用绝对路径或 `..`。普通库名、编译宏和 CMake 包名会按各自语法校验，包含换行、分号或未转义引号等不安全内容的清单会被拒绝。

`x64`、`Win32` 和 `ARM64` 等 IDE 平台名会结合当前操作系统映射为规范平台 ID。加入支持库前会校验目标平台；不兼容的支持库及其依赖不会写入项目。

项目引用会保存清单版本、API/IDE 约束、ABI、平台、工具链和构建配置。每次构建前都会重新校验，
因此用户在加入支持库后切换 Debug/Release、x64/Win32 或编译器时，不会误用不兼容的二进制文件。

## 复杂 C++ 声明与符号索引

内置轻量解析器适合稳定的 C 风格声明。模板、重载、namespace、类方法、函数指针、宏展开和复杂条件编译，
建议由支持库发布流程使用 Clang AST 等工具离线生成符号索引，并在清单中填写：

```json
{
  "symbol_index": "symbols.json",
  "files": ["symbols.json"]
}
```

索引结构与 `LibrarySymbolSet.to_dict()` 一致，根节点包含 `functions`、`types`、`constants` 和可选的
`diagnostics` 数组。函数参数、类型成员和中文显示名都可完整记录，IDE 会直接用于详情页、候选和高亮。

## 第三方清单校验

发布或导入第三方支持库前，可独立运行：

```powershell
.\.venv\Scripts\python.exe tools\validate_support_library.py path\to\library.sulib `
  --platform x64 --configuration Release --compiler cl.exe
```

命令会检查清单字段、文件完整性、依赖拓扑和版本范围、符号索引/头文件诊断，以及当前平台、ABI、
工具链和构建配置兼容性。自动化发布流程可增加 `--json` 获取机器可读结果；退出码 `0` 表示通过，
`1` 表示库存在诊断，`2` 表示目标路径或清单无法读取。

依赖按“目标所在模块目录 → `--dependency-dir` 指定目录 → 用户模块目录 → IDE 内置目录”的顺序
发现，目标清单会覆盖同 ID 的已安装版本。私有依赖目录可重复指定，例如：

```powershell
.\.venv\Scripts\python.exe tools\validate_support_library.py path\to\widget.sulib `
  --compiler cl.exe --dependency-dir path\to\private_modules
```

## 项目使用流程

左侧“支持库”页展示当前已发现的清单。详情页可查看基本信息、源码和文件清单、平台、依赖、导出函数、类型、常量及解析诊断。

点击“添加到当前项目”会完成以下操作：

1. 解析并校验完整依赖拓扑。
2. 按稳定的 `module_id` 过滤已有引用。
3. 在单次历史事务中加入依赖和目标支持库。
4. 刷新项目树、候选、高亮、中文符号映射和所有已打开代码页。

按钮会区分“添加到当前项目”“已加入当前项目”和“已加入（已禁用）”。已禁用引用不会被重复添加，其符号也不会进入当前项目的编辑器候选。

直接编译和 CMake 导出使用同一组引用字段：源码通过目标源文件参与构建，include、宏、库目录和库名进入编译链接参数，运行时文件随产物发布。项目打开或切换后，清单、依赖、版本和平台问题统一显示在“错误列表”。
