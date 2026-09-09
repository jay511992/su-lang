# C++ 支持库开发说明

## 目录约定

```text
my-library/
├─ 图形库.sumod
├─ include/              # 对外头文件
├─ lib/                  # .lib/.a/.so/.dylib
├─ bin/                  # 动态库运行时文件
└─ docs/index.md         # 命令、类型和使用说明
```

## 清单

```json
{
  "id": "graphics",
  "name": "图形库",
  "version": "1.0.0",
  "kind": "dynamic",
  "platforms": ["windows-x64"],
  "include_dirs": ["include"],
  "library_dirs": ["lib"],
  "libraries": ["graphics"],
  "runtime_files": ["bin/graphics.dll"],
  "dependencies": [],
  "documentation": "docs/index.md"
}
```

将清单文件命名为 `模块名.sumod`。旧版 `eide-module.json` 仍可读取。`kind` 只能使用 `static` 或 `dynamic`。路径相对于清单所在目录。模块 ID 必须稳定且不能包含空白；版本升级不应改变 ID。

## 加载流程

`ModuleLoader.discover()` 扫描模块目录并读取清单，`ModuleRegistry` 检查重复 ID、解析依赖拓扑并保留诊断。工程引用仍通过 `Program.module_references` 保存；不要把清单对象序列化进 AST。

## C++ 对接建议

- 头文件提供明确的 C/C++ ABI 和初始化/释放接口。
- 动态库必须列出运行时文件，构建或运行阶段由宿主复制到目标目录。
- 静态库必须列出依赖库和链接顺序。
- 每个导出命令、数据类型和错误码写入 `docs/index.md`。
- 同时提供 Debug/Release 和目标平台版本，并在清单中准确填写平台。
