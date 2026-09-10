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

## 头文件符号解析

支持库可在清单的 `headers` 字段中列出头文件，IDE 会自动解析其中的函数与类型声明，提取的符号将出现在代码补全列表中。

### 元数据注释

在函数声明上方使用 `// @` 前缀的注释为声明附加元数据：

```c
// @name 创建窗口
// @description 创建一个新的图形窗口并返回句柄
// @param title 窗口标题文本
// @param width 窗口宽度（像素）
// @param height 窗口高度（像素）
// @return 窗口句柄，失败返回 -1
int create_window(const char* title, int width, int height);
```

支持的元数据键：

| 键 | 说明 |
|----|------|
| `@name` | 函数显示名称（可使用中文，覆盖原始函数名） |
| `@description` | 函数说明 |
| `@param 参数名 说明` | 参数说明 |
| `@return` | 返回值说明 |
| `@remark` | 备注 |

### 提取的符号

- **函数**：返回类型、名称、参数列表（含类型与引用/数组标记）
- **类型**：`typedef` 别名、`struct`、`enum` 名称

### 在清单中声明头文件

```json
{
  "id": "graphics",
  "name": "图形库",
  "headers": ["include/graphics.h"]
}
```

在工程的"配置模块引用"对话框中也可直接添加头文件并点击"解析符号"预览提取结果。

## C++ 对接建议

- 头文件提供明确的 C/C++ ABI 和初始化/释放接口。
- 动态库必须列出运行时文件，构建或运行阶段由宿主复制到目标目录。
- 静态库必须列出依赖库和链接顺序。
- 每个导出命令、数据类型和错误码写入 `docs/index.md`。
- 同时提供 Debug/Release 和目标平台版本，并在清单中准确填写平台。
