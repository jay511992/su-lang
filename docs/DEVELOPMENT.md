# SuLang IDE 开发指南

## 环境

使用 Python 3.10 或更高版本，并创建虚拟环境：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## 常用命令

```powershell
python -m pytest -q
python -m mypy
python -m coverage run -m pytest
python -m coverage report --fail-under=70
ruff check .
python app.py
```

持续集成使用项目支持的最低版本 Python 3.10，并在 Windows 无窗口 Qt
环境下执行上述质量检查。类型检查覆盖全部生产源码，分支覆盖率防回退阈值为 70%；
新增生产模块必须纳入相同门禁，不能通过全局忽略掩盖问题。

## 分层约束

界面代码放在 `ui/`，文档状态放在 `state/`，稳定数据结构放在 `model/`，文件和索引访问放在 `storage/`。编译、调试和转换层不得依赖 Qt 控件。

## 数据安全

项目保存先把 `.suproj` Manifest、各 `.su` 源码和汇总源码完整暂存，再按稳定顺序发布，
清单最后替换；已有目标在同一暂存目录备份，中途失败按逆序逐文件恢复。回滚自身失败时
保留恢复材料并附加目录信息，不得用清理异常覆盖最初保存错误。已有项目文件仍会在保存
前生成带时间戳的 `.bak-YYYYMMDD-HHMMSS` 备份。

## 提交前检查

提交前运行完整测试、完整 mypy、70% 分支覆盖率门禁和 `ruff check .`。涉及项目格式、
AST 或序列化的改动必须增加往返测试和旧版本兼容测试。

`pyproject.toml` 是依赖和构建元数据的唯一来源；`requirements.txt` 只列运行时依赖，
`requirements-dev.txt` 通过 `-r requirements.txt` 复用运行时依赖。发布前应验证
`pip install -e ".[dev]"`、wheel 构建和 `tools/package_windows.ps1` 的资源复制结果。
便携脚本先在临时目录完成全部复制，再以目录替换发布；只会覆盖带
`.sulang-portable-package` 标记的既有便携包，普通目录会被拒绝以防误删除。

## 性能与发布验证

启动和大型编辑器性能使用独立 Python 进程采样，避免模块缓存污染结果。报告用于同机、
同版本环境下的趋势比较，不设置跨机器的固定毫秒门禁：

```powershell
python tools/benchmark_performance.py --samples 3 --editor-lines 5000 `
  --output build/performance.json
```

发布机器具备随附 GCC 时，可增加 `--include-build`，将全新临时项目的首次真实构建
耗时、进程树峰值工作集和产物大小写入同一报告。

Windows CI 固定执行一次 100 行轻量采样，并将 schema v2 JSON 报告保存 30 天；报告
只用于同类运行的趋势比较，不设置共享构建机耗时或内存硬阈值。

发布前先更新清单，再检查工作区内的清单可由当前声明和工具链完整复现：

```powershell
python tools/generate_release_manifest.py --require-tools
python tools/generate_release_manifest.py --require-tools --check
```

`docs/RELEASE_ENVIRONMENT.json` 不包含生成时间或本机绝对路径，记录项目依赖声明、
本次验证环境和随附工具链校验值。wheel 与 Windows 便携包必须包含该文件；发布测试会
同时检查清单内容一致性、wheel 数据文件和便携目录资源。


