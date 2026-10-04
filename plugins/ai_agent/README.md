# AI Agent 插件

此目录独立维护模型通信、工具循环、会话及源码审阅界面。宿主接口位于 `ide_api/`，禁止从本目录导入主窗口、表格、文档状态或可变 AST。Agent 展示层使用本地 `QWebEngineView` 加载 `web/` 页面，Python `AgentPanel` 继续负责任务线程、会话和源码事务。

入口为 `plugin.AgentPlugin`，由 `plugins.manager.AI_AGENT` 显式注册并延迟加载。提供 `widget(parent)` 与 `shutdown()`；关闭时必须取消网络、停止 UI 定时器并忽略迟到结果。

使用 **视图 → AI Agent** / **Ctrl+Alt+A** 打开，配置互联网兼容接口协议、地址、支持工具调用的模型名称与 API Key。内置 `Chat Completions（兼容）` 适配器；协议能力会控制流式工具、模型发现等控件，不支持流式工具时自动使用普通 JSON。设置可获取 `/models` 列表，并调整超时、工具轮数和上下文上限；插件不安装、发现或启动本地推理服务。输入栏提供手动审批、自动打开审阅页和自动应用三种源码变更策略；自动应用仍须通过源码诊断、项目版本和宿主事务检查，不开放 Shell 或任意文件访问。所有修改均生成易代码差异，由宿主解析、提交，再渲染表格。Agent 会把 API Key 保存到 Windows Credential Manager，重启后自动恢复；旧版 `QSettings` 密钥会在成功写入系统凭据后迁移并删除，密钥不会写入项目、会话或源码。

已保存项目可在根目录提供 UTF-8 `AGENTS.md`，最大 32768 字节。宿主建立快照时读取一次，忽略子目录文件、超限内容和解析到项目外部的链接；“任务规划”详情会显示本轮采用的来源。项目指令低于当前用户任务，高于源码与工具数据，不能扩展 Agent 的工具权限。

已保存项目还会向模型提供 `check_build`。该工具只用宿主 `BuildService` 在一次性目录编译隔离快照中的候选程序，不发布或启动产物，也不开放任意命令；反馈隐藏绝对路径并限制为 20000 字符。停止任务或切换项目会取消构建，构建失败或检查后继续编辑会暂停自动应用。

维护与使用约定见 [Agent 设计与接口](../../docs/Agent设计与接口.md)。插件不增加第三方运行依赖，网络使用标准库；UI 复用项目已有 PySide6。

真实互联网 API 兼容探测由 `tools/probe_agent_compatibility.py` 独立执行，只发送合成消息。专用配置为 `EIDE_AGENT_COMPAT_REMOTE_URL`、`EIDE_AGENT_COMPAT_REMOTE_MODEL`、`EIDE_AGENT_COMPAT_REMOTE_KEY` 和可选服务标签；脱敏报告不含端点、模型名、提示词、响应正文、项目源码或密钥。

定向检查：

```powershell
.venv/Scripts/python.exe -m pytest -q tests/test_agent_build.py tests/test_agent_workspace.py tests/test_agent_engine.py tests/test_agent_provider.py tests/test_agent_provider_registry.py tests/test_agent_compatibility.py tests/test_agent_context.py tests/test_agent_sessions.py tests/test_agent_credentials.py tests/test_agent_ui.py tests/test_build_cancellation.py
.venv/Scripts/ruff.exe check ide_api plugins services/source_workspace.py ui/plugin_host.py
.venv/Scripts/python.exe -m mypy ide_api plugins services/source_workspace.py ui/plugin_host.py
```
