from pathlib import Path

from model.build_configuration import BuildConfiguration
from services.build_service import BuildService


def test_effective_configuration_delegates_toolchain_resolution(tmp_path, monkeypatch):
    """验证构建服务集中处理工具链配置解析。"""
    configuration = BuildConfiguration(auto_toolchain=False)
    resolved = BuildConfiguration(auto_toolchain=False, compiler="clang++")
    monkeypatch.setattr(
        "services.build_service._resolve_toolchain_configuration",
        lambda value, root: resolved,
    )

    assert BuildService().effective_configuration(configuration, tmp_path) is resolved


def test_inspect_toolchain_reports_missing_bundle(tmp_path, monkeypatch):
    """验证工具链检查返回可供 UI 展示的诊断文本。"""
    configuration = BuildConfiguration(auto_toolchain=True)
    monkeypatch.setattr("services.build_service._ide_tools_root", lambda: Path(tmp_path))
    monkeypatch.setattr(
        "services.build_service._inspect_bundled_toolchain",
        lambda root: {"exists": True, "missing": ["compiler"]},
    )

    available, message = BuildService().inspect_toolchain(configuration)

    assert available is False
    assert "C++ 编译器" in message
