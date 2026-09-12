# SuLang 支持库规范（`.sulib`）

IDE 内置支持库统一放在：

```text
<IDE目录>/lib/<英文目录名>/
```

每个支持库目录必须使用英文名称，只读取目录内按文件名排序后的第一个 `.sulib` 文件作为清单入口。其余 `.sulib` 文件不会合并，适合保留备用版本或迁移文件。旧版 `.sumod` 和 `eide-module.json` 仅用于兼容读取。

```text
lib/
└─ netcore/
   ├─ netcore.sulib
   ├─ include/
   │  └─ netcore.h
   ├─ lib/
   │  └─ libnetcore.a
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
  "files": ["include/netcore.h", "lib/libnetcore.dll.a", "runtime/netcore.dll"],
  "headers": ["include/netcore.h"],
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

- `id`：英文稳定标识，只允许字母、数字、下划线和短横线，必须以字母开头。
- `name`：界面显示名称，可以使用中文。
- `version`：支持库版本。
- `author`、`homepage`：作者和项目主页。
- `description` / `documentation`：简介和文档路径或说明文本。
- `kind`：`static`、`dynamic` 或 `module`。
- `systems`：支持的平台标识，例如 `windows-x64`、`windows-x86`、`linux-x64`。
- `files`：支持库目录内需要分发或校验的全部文件。
- `headers`：用于 C++ include 和代码补全解析的头文件。
- `include_dirs`：编译器头文件搜索目录。
- `library_dirs`：编译器库文件搜索目录。
- `libraries`：链接库名或库文件相对路径。
- `runtime_files`：运行时需要复制到输出目录的 DLL/共享库文件。
- `compile_definitions`：编译宏定义，可写 `NAME=VALUE`。
- `dependencies`：其他 `.sulib` 的 `id` 列表，加载时进行拓扑解析。

所有文件路径必须是支持库目录内的相对路径，不能使用绝对路径或 `..`。清单加载后，头文件进入代码补全，include 和链接字段进入直接 C++ 编译流程。

标准发现位置为：

```text
<IDE目录>/lib/
<项目目录>/modules/
%USERPROFILE%/.sulang/modules/
```

## IDE 中查看支持库

启动 IDE 后，左侧“支持库”页会直接列出已发现的支持库。单击支持库名称，中央编辑区域会打开富文本详情页，内容包括基本信息、平台与构建参数、头文件及全部文件清单、运行时文件、依赖、头文件解析出的函数和类型、解析诊断以及原始 `.sulib` 清单。详情页为只读视图，修改支持库时直接编辑对应目录中的 `.sulib` 文件并重新启动 IDE 即可重新扫描。
