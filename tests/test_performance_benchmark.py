"""性能趋势采集工具的数据契约与独立进程冒烟测试。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "benchmark_performance.py"
WORKFLOW = ROOT / ".github" / "workflows" / "quality.yml"


@pytest.mark.integration
@pytest.mark.slow
def test_performance_benchmark_writes_repeatable_report_shape(tmp_path):
    """验证启动和编辑器采样均来自子进程，并输出可持续比较的 JSON。"""
    output = tmp_path / "performance.json"
    environment = dict(os.environ)
    environment["QT_QPA_PLATFORM"] = "offscreen"
    environment["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--samples",
            "1",
            "--editor-lines",
            "100",
            "--output",
            str(output),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["schema_version"] == 2
    assert report["configuration"] == {
        "samples": 1,
        "editor_lines": 100,
        "qt_platform": "offscreen",
        "include_build": False,
    }
    assert set(report["environment"]) == {"python_version", "pyside_version", "platform"}
    assert report["startup"]["median"]["total_ms"] > 0
    assert report["startup"]["median"]["widget_count"] > 0
    assert report["startup"]["median"]["process_tree_peak_mib"] > 0
    assert report["editor"]["median"]["line_count"] == 100
    assert report["editor"]["median"]["document_blocks"] == 100
    assert report["editor"]["median"]["scroll_cycle_ms"] > 0
    assert "build" not in report


@pytest.mark.integration
@pytest.mark.slow
def test_performance_benchmark_can_measure_real_first_build(tmp_path):
    """验证显式启用后采集真实首次构建时间、产物和整个进程树内存。"""
    compiler = ROOT / "tools" / "mingw64" / "bin" / "g++.exe"
    if not compiler.is_file():
        pytest.skip("未安装随附 MinGW 工具链")
    output = tmp_path / "performance-build.json"
    environment = dict(os.environ)
    environment["QT_QPA_PLATFORM"] = "offscreen"
    environment["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--samples",
            "1",
            "--editor-lines",
            "100",
            "--include-build",
            "--output",
            str(output),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["configuration"]["include_build"] is True
    assert report["build"]["median"]["first_build_ms"] > 0
    assert report["build"]["median"]["process_tree_peak_mib"] > 0
    assert report["build"]["median"]["artifact_bytes"] > 0
    assert report["build"]["median"]["command_count"] >= 1


def test_performance_benchmark_rejects_unsafe_workload_values(tmp_path):
    """验证异常采样规模快速失败，不创建空报告。"""
    output = tmp_path / "performance.json"
    environment = dict(os.environ)
    environment["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--samples", "0", "--output", str(output)],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert completed.returncode != 0
    assert "采样次数" in completed.stderr
    assert not output.exists()


def test_quality_workflow_archives_lightweight_performance_report():
    """验证 CI 保留可比较报告，且不引入跨机器耗时阈值或随附 GCC 依赖。"""
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "tools/benchmark_performance.py" in workflow
    assert "--samples 1" in workflow
    assert "--editor-lines 100" in workflow
    assert "--output build/performance-ci.json" in workflow
    assert "actions/upload-artifact@v4" in workflow
    assert "path: build/performance-ci.json" in workflow
    assert "--include-build" not in workflow
