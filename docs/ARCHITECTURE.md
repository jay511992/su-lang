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
- C++ 声明：`SourceSerializer` 负责 `namespace`、函数、参数、变量和 `struct/class` 的文本往返，表格编辑器不直接解析文本。
- 新编译器：实现 `CompilerConnector` 兼容接口，保留 `BuildPlan` 和诊断格式。
- 新支持库：提供任意名称的 `.sulib` 清单，由 `ModuleLoader` 发现并注册。清单中的 `include_dirs`、`library_dirs`、`libraries`、`headers` 和 `dependencies` 会在工程引用后参与头文件解析、代码补全和直接编译链接；支持库可放在 IDE `lib/`、项目 `modules/` 或用户 `.sulang/modules/` 目录。
- 新插件：通过稳定节点 ID、命令服务和事件接口访问工程，不直接修改控件内部状态。

## 修改流程

1. 先修改 `model` 数据结构和 schema 迁移。
2. 再通过 `state` 增加校验、事务和历史记录。
3. 更新 `storage` 文本序列化。
4. 实现转换/构建层的纯 Python 能力。
5. 最后在 `ui` 接入操作和诊断显示。
6. 为往返、错误、迁移和 Qt 交互补充测试。


