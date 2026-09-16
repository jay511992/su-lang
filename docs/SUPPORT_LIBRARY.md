# SuLang 支持库规范（`.sulib`）

支持库由清单、头文件、可选源码或二进制库及运行时文件组成。IDE 同时扫描以下目录，优先级从高到低为：

```text
<项目目录>/modules/
%USERPROFILE%/.sulang/modules/
<IDE目录>/lib/
<IDE目录>/modules/
```

相同 `id` 只加载优先级最高的清单，错误列表会同时显示保留来源和被忽略来源。项目切换时会重新发现支持库，旧项目的私有库不会残留到新项目。

每个支持库目录必须使用英文名称。IDE 只读取目录内按文件名排序后的第一个 `.sulib` 文件；旧版 `.sumod` 和 `eide-module.json` 仅用于兼容读取。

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
  "author": "SuLang Team",
  "homepage": "https://example.invalid/netcore",
  "description": "提供 TCP 和 HTTP 基础能力。",
  "kind": "dynamic",
  "systems": ["windows-x64", "windows-x86"],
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
  "dependencies": [],
  "documentation": "docs/README.md"
}
```

字段说明：

- `id`：稳定标识，只允许字母、数字、下划线和短横线，必须以字母开头。
- `name`：界面显示名称，可以使用中文；写入项目引用时会转换为合法标识符。
- `version`：支持库版本，加入项目后同时记录为 `module_version`。
- `author`、`homepage`：作者和项目主页。
- `description` / `documentation`：简介和文档路径或说明文本。
- `kind`：`static`、`dynamic` 或 `module`，分别映射为独立的项目引用类型。
- `systems`：支持的平台标识，例如 `windows-x64`、`windows-x86`、`linux-arm64` 或 `native`。
- `files`：需要分发和校验的全部文件，必须包含已声明的头文件、源码、运行时文件和显式库文件。
- `headers`：用于生成 include 和解析代码候选的头文件。
- `sources`：直接加入当前目标的 `.c`、`.cc`、`.cpp` 或 `.cxx` 源码。
- `include_dirs`：编译器头文件搜索目录。
- `library_dirs`：编译器库文件搜索目录。
- `libraries`：安全的普通库名或库文件相对路径。
- `runtime_files`：构建成功后复制到输出目录的 DLL 或共享库文件。
- `compile_definitions`：编译宏定义，可写 `NAME` 或 `NAME=VALUE`。
- `dependencies`：其他支持库的 `id` 列表，加入项目时按拓扑顺序自动加入。

所有文件路径必须位于支持库目录内，不能使用绝对路径或 `..`。普通库名、编译宏和 CMake 包名会按各自语法校验，包含换行、分号或未转义引号等不安全内容的清单会被拒绝。

`x64`、`Win32` 和 `ARM64` 等 IDE 平台名会结合当前操作系统映射为规范平台 ID。加入支持库前会校验目标平台；不兼容的支持库及其依赖不会写入项目。

## 项目使用流程

左侧“支持库”页展示当前已发现的清单。详情页可查看基本信息、源码和文件清单、平台、依赖、导出函数、类型、常量及解析诊断。

点击“添加到当前项目”会完成以下操作：

1. 解析并校验完整依赖拓扑。
2. 按稳定的 `module_id` 过滤已有引用。
3. 在单次历史事务中加入依赖和目标支持库。
4. 刷新项目树、候选、高亮、中文符号映射和所有已打开代码页。

按钮会区分“添加到当前项目”“已加入当前项目”和“已加入（已禁用）”。已禁用引用不会被重复添加，其符号也不会进入当前项目的编辑器候选。

直接编译和 CMake 导出使用同一组引用字段：源码通过目标源文件参与构建，include、宏、库目录和库名进入编译链接参数，运行时文件随产物发布。项目打开或切换后，清单、依赖、版本和平台问题统一显示在“错误列表”。
