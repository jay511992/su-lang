# 参与贡献

感谢帮助完善 SuLang（速语言）IDE。项目目前处于原型阶段，接口和项目格式仍可能调整。
首次贡献先阅读 [README](README.md)、[开发指南](docs/开发指南.md)和[项目地图](docs/项目地图.md)。

## 贡献许可

项目自有代码采用 [MIT 许可证](LICENSE)，允许商用、复制、修改、二次开发及闭源分发，
分发代码或其重要部分时须保留版权与许可声明。除另有明确约定外，提交并同意合入的贡献以 MIT 许可提供。
目前不要求签署额外 CLA，也不要求版权转让；贡献者应确保有权提交及授权相关内容。
新增第三方代码、图片、文档须注明来源和许可证，不得将无权授权的材料改标为 MIT。

## 开发环境

Windows 是当前原生编译、MFC 和 CDB 调试的主要验证平台。日常开发统一 Python 3.14 和项目虚拟环境：

```powershell
git clone https://github.com/jay511992/su-lang.git
Set-Location su-lang
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe app.py
```

发行兼容下限仍为 Python 3.10。修改文档、Python 逻辑或 UI 不要求先下载 C++ 工具链；
真实构建和原生调试才需要 MSVC。源码仓库不包含该工具链，按[下载与配置说明](docs/MSVC工具链下载与配置.md)单独安装。
AI Agent 是可选功能，使用用户配置的互联网 API，不安装本地模型；普通贡献不需要 API Key。

## 提交问题和变更

- 普通缺陷附复现步骤、期望/实际行为、IDE 版本、Python/PySide6 版本；构建问题另附平台、配置和工具链版本。
- 提交最小、脱敏的示例，不要上传商业源码、API Key、聊天记录或个人绝对路径。安全问题按 [SECURITY](SECURITY.md)处理。
- GitHub 使用 Issue/Pull Request；`.github/` 模板用于 GitHub 镜像，GitHub 可复制同样内容手工填写。
- 每个 PR 聚焦一个问题，说明行为变化、验证命令和未覆盖范围；格式迁移需说明兼容/恢复方案。
- 提交信息使用简短中文说明，可使用 `feat:`、`fix:`、`docs:`、`test:`、`chore:` 前缀。

## 代码与验证约定

注释使用中文。保持 `ui → services/state → model/storage` 的分层；插件通过 `ide_api` 接入，
不要让底层依赖界面，也不要在控件里重复实现语法规则。依赖以 `pyproject.toml` 为准，修改时同步 `requirements*.txt`。

按影响范围选择测试，非复杂改动不运行无关全量测试。例如修改构建参数：

```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:PYTHONUTF8 = "1"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_standalone_executable.py
.\.venv\Scripts\python.exe -m ruff check --no-cache compiler/build_manager.py tests/test_standalone_executable.py
git diff --check
```

新增行为增加定向回归；涉及格式、AST、序列化时包含往返和兼容测试。需要类型检查时使用开发指南中的命令。
真实外部编译测试缺少工具时允许明确跳过，不得通过伪造“通过”掩盖缺失环境。
完整测试、覆盖率和性能采样由 CI/正式发布承担，GitHub 工作流不会自动在 GitHub 执行。

主线任务完成后更新 `docs/任务清单.md` 和 `docs/项目地图.md`，记录真实验证范围，清理本次临时文件。
讨论聚焦事实，尊重其他贡献者；不在公开讨论中发布个人信息或敏感材料。
