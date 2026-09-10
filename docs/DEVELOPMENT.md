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
python -m coverage run -m pytest
python -m coverage report
ruff check .
python app.py
```

## 分层约束

界面代码放在 `ui/`，文档状态放在 `state/`，稳定数据结构放在 `model/`，文件和索引访问放在 `storage/`。编译、调试和转换层不得依赖 Qt 控件。

## 数据安全

项目保存使用临时文件替换；已有项目文件会在覆盖前生成带时间戳的 `.bak-YYYYMMDD-HHMMSS` 备份。项目数据使用 `.suproj` Manifest 和 `.su` 源码保存。

## 提交前检查

提交前运行完整测试和 `ruff check .`。涉及项目格式、AST 或序列化的改动必须增加往返测试和旧版本兼容测试。


