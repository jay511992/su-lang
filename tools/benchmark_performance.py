"""在独立进程中采集 SuLang IDE 启动和大型编辑器性能趋势。"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUNDLED_COMPILER = PROJECT_ROOT / "tools" / "mingw64" / "bin" / "g++.exe"


def _milliseconds(start: float, end: float) -> float:
    return round((end - start) * 1000, 3)


def _python_peak_mib() -> float:
    _current, peak = tracemalloc.get_traced_memory()
    return round(peak / (1024 * 1024), 3)


def _startup_sample(*, welcome: bool = False) -> dict[str, object]:
    """在当前新进程中测量导入、应用创建、控件数量和 Python 堆峰值。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    tracemalloc.start()
    started = time.perf_counter()
    import PySide6
    from PySide6.QtWidgets import QApplication

    qt_imported = time.perf_counter()
    application = QApplication.instance() or QApplication([])
    application_created = time.perf_counter()
    if welcome:
        from app import StartupWindow as Window
    else:
        from ui.main_window import MainWindow as Window

    application_imported = time.perf_counter()
    window = Window()
    window.show()
    application.processEvents()
    window_created = time.perf_counter()
    sample: dict[str, object] = {
        "qt_import_ms": _milliseconds(started, qt_imported),
        "qapplication_create_ms": _milliseconds(qt_imported, application_created),
        "application_import_ms": _milliseconds(application_created, application_imported),
        "window_create_ms": _milliseconds(application_imported, window_created),
        "total_ms": _milliseconds(started, window_created),
        "python_peak_mib": _python_peak_mib(),
        "widget_count": len(application.allWidgets()),
        "python_version": platform.python_version(),
        "pyside_version": PySide6.__version__,
        "platform": platform.platform(),
    }
    window.close()
    window.deleteLater()
    application.processEvents()
    tracemalloc.stop()
    return sample


def _large_source(line_count: int) -> str:
    """生成稳定的嵌套流程混合源码，覆盖普通行、条件头和尾部布局。"""
    lines: list[str] = []
    for index in range(line_count):
        position = index % 20
        if position == 0:
            lines.append(f".如果（计数值 < {index + 20}）")
        elif position == 19:
            lines.append("如果结束（）")
        else:
            lines.append(f"    处理数据（{index}）")
    return "\n".join(lines)


def _editor_sample(line_count: int) -> dict[str, object]:
    """在当前新进程中测量大型编辑器载入、首次布局和滚动周期。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ui.code_editor import CodeEditor

    application = QApplication.instance() or QApplication([])
    source = _large_source(line_count)
    tracemalloc.start()
    started = time.perf_counter()
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(1000, 700)
    constructed = time.perf_counter()
    editor.setPlainText(source)
    text_loaded = time.perf_counter()
    editor.show()
    # 处理补全、流程线和滚动范围的延迟更新，首次布局计时包含真实绘制。
    for _index in range(3):
        application.processEvents()
    editor.viewport().repaint()
    application.processEvents()
    first_layout = time.perf_counter()
    scrollbar = editor.verticalScrollBar()
    maximum = scrollbar.maximum()
    scroll_started = time.perf_counter()
    for step in (*range(21), *range(19, -1, -1)):
        scrollbar.setValue(maximum * step // 20 if maximum else 0)
        editor.viewport().repaint()
        application.processEvents()
    scroll_finished = time.perf_counter()
    sample: dict[str, object] = {
        "editor_construct_ms": _milliseconds(started, constructed),
        "text_load_ms": _milliseconds(constructed, text_loaded),
        "first_layout_ms": _milliseconds(text_loaded, first_layout),
        "scroll_cycle_ms": _milliseconds(scroll_started, scroll_finished),
        "total_ms": _milliseconds(started, scroll_finished),
        "python_peak_mib": _python_peak_mib(),
        "line_count": line_count,
        "document_blocks": editor.blockCount(),
        "scroll_maximum": maximum,
    }
    editor.close()
    editor.deleteLater()
    application.processEvents()
    tracemalloc.stop()
    return sample


def _build_sample() -> dict[str, object]:
    """在全新临时项目中测量随附工具链的首次生成、编译与发布。"""
    if not BUNDLED_COMPILER.is_file():
        raise FileNotFoundError(f"未安装随附 C++ 编译器：{BUNDLED_COMPILER}")
    from compiler.build_manager import BuildManager
    from model.ast import Assembly, Program, Statement, Subroutine
    from model.build_configuration import BuildConfiguration

    routine = Subroutine(
        name="_启动子程序",
        statements=[Statement(text='打印输出（"BENCHMARK_OK"）')],
    )
    program = Program(
        name="performance_build",
        assemblies=[Assembly(name="main_assembly", subroutines=[routine])],
    )
    program.ensure_code_files()
    configuration = BuildConfiguration(
        name="Debug",
        auto_toolchain=False,
        compiler=str(BUNDLED_COMPILER),
        process_timeout=120,
    )
    tracemalloc.start()
    with tempfile.TemporaryDirectory(prefix="sulang-performance-") as directory:
        project_root = Path(directory)
        started = time.perf_counter()
        result = BuildManager().build(program, project_root, configuration)
        finished = time.perf_counter()
        if not result.success or result.output_path is None or not result.output_path.is_file():
            raise RuntimeError(result.output or "真实首次构建未生成产物")
        sample: dict[str, object] = {
            "first_build_ms": _milliseconds(started, finished),
            "python_peak_mib": _python_peak_mib(),
            "generated_file_count": len(result.generated),
            "source_file_count": len(result.source_files),
            "command_count": len(result.commands),
            "artifact_bytes": result.output_path.stat().st_size,
            "compiler": BUNDLED_COMPILER.relative_to(PROJECT_ROOT).as_posix(),
        }
    tracemalloc.stop()
    return sample


def _child_sample(kind: str, editor_lines: int) -> dict[str, object]:
    if kind == "welcome":
        return _startup_sample(welcome=True)
    if kind == "startup":
        return _startup_sample()
    if kind == "editor":
        return _editor_sample(editor_lines)
    if kind == "build":
        return _build_sample()
    raise ValueError(f"未知性能采集类型：{kind}")


def _windows_process_tree_rss(root_pid: int) -> int | None:
    """汇总 Windows 指定进程及其仍在运行的后代工作集。"""
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snapshot in {0, ctypes.c_void_p(-1).value}:
        return None
    parents: dict[int, int] = {}
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        available = bool(kernel32.Process32FirstW(snapshot, ctypes.byref(entry)))
        while available:
            parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            available = bool(kernel32.Process32NextW(snapshot, ctypes.byref(entry)))
    finally:
        kernel32.CloseHandle(snapshot)
    process_ids = {root_pid}
    changed = True
    while changed:
        changed = False
        for process_id, parent_id in parents.items():
            if parent_id in process_ids and process_id not in process_ids:
                process_ids.add(process_id)
                changed = True
    total = 0
    measured = False
    for process_id in process_ids:
        handle = kernel32.OpenProcess(0x0410, False, process_id)
        if not handle:
            continue
        try:
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                total += int(counters.WorkingSetSize)
                measured = True
        finally:
            kernel32.CloseHandle(handle)
    return total if measured else None


def _linux_process_tree_rss(root_pid: int) -> int | None:
    """从 procfs 汇总 Linux 指定进程树的驻留内存。"""
    pending = [root_pid]
    visited: set[int] = set()
    total_kib = 0
    measured = False
    while pending:
        process_id = pending.pop()
        if process_id in visited:
            continue
        visited.add(process_id)
        status = Path(f"/proc/{process_id}/status")
        children = Path(f"/proc/{process_id}/task/{process_id}/children")
        try:
            for line in status.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("VmRSS:"):
                    total_kib += int(line.split()[1])
                    measured = True
                    break
            pending.extend(int(value) for value in children.read_text(encoding="ascii").split())
        except (FileNotFoundError, PermissionError, ProcessLookupError, ValueError):
            continue
    return total_kib * 1024 if measured else None


def _process_tree_rss(root_pid: int) -> int | None:
    """返回当前平台可观测的进程树驻留内存，无法采集时返回空。"""
    if os.name == "nt":
        return _windows_process_tree_rss(root_pid)
    if sys.platform.startswith("linux"):
        return _linux_process_tree_rss(root_pid)
    return None


def _run_child(kind: str, editor_lines: int) -> dict[str, object]:
    """用全新解释器运行单次采样，隔离导入缓存和上一轮 Qt 状态。"""
    environment = dict(os.environ)
    environment["QT_QPA_PLATFORM"] = "offscreen"
    environment["PYTHONUTF8"] = "1"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "tools.benchmark_performance",
            "--child",
            kind,
            "--editor-lines",
            str(editor_lines),
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    peak_rss = 0
    deadline = time.monotonic() + 180
    while process.poll() is None:
        current_rss = _process_tree_rss(process.pid)
        if current_rss is not None:
            peak_rss = max(peak_rss, current_rss)
        if time.monotonic() >= deadline:
            process.kill()
            stdout, stderr = process.communicate()
            message = (stderr or stdout).strip()
            raise RuntimeError(f"{kind} 性能采集超时：{message}")
        time.sleep(0.01)
    stdout, stderr = process.communicate()
    if process.returncode:
        message = (stderr or stdout).strip()
        raise RuntimeError(f"{kind} 性能采集失败：{message}")
    lines = [line for line in stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError(f"{kind} 性能采集没有返回结果")
    data = json.loads(lines[-1])
    if not isinstance(data, dict):
        raise TypeError(f"{kind} 性能采集结果格式无效")
    if peak_rss:
        data["process_tree_peak_mib"] = round(peak_rss / (1024 * 1024), 3)
    return data


def _median_metrics(samples: list[dict[str, object]]) -> dict[str, float]:
    """只汇总数值指标；环境文本和原始样本保持原样供审计。"""
    result: dict[str, float] = {}
    keys = {key for sample in samples for key, value in sample.items() if isinstance(value, (int, float))}
    for key in sorted(keys):
        values: list[float] = []
        for sample in samples:
            value = sample.get(key)
            if isinstance(value, (int, float)):
                values.append(float(value))
        if values:
            result[key] = round(float(statistics.median(values)), 3)
    return result


def collect_report(samples: int, editor_lines: int, *, include_build: bool = False) -> dict[str, object]:
    """采集完整报告；不设置跨机器耗时阈值，只保存趋势所需数据。"""
    if not 1 <= samples <= 20:
        raise ValueError("采样次数必须在 1 到 20 之间")
    if not 10 <= editor_lines <= 100_000:
        raise ValueError("编辑器行数必须在 10 到 100000 之间")
    startup_samples = [_run_child("startup", editor_lines) for _index in range(samples)]
    editor_samples = [_run_child("editor", editor_lines) for _index in range(samples)]
    welcome_samples = [_run_child("welcome", editor_lines) for _index in range(samples)]
    build_samples = [_run_child("build", editor_lines) for _index in range(samples)] if include_build else []
    environment = {
        key: startup_samples[0][key]
        for key in ("python_version", "pyside_version", "platform")
        if key in startup_samples[0]
    }
    report: dict[str, object] = {
        "schema_version": 2,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "environment": environment,
        "configuration": {
            "samples": samples,
            "editor_lines": editor_lines,
            "qt_platform": "offscreen",
            "include_build": include_build,
        },
        "startup": {"median": _median_metrics(startup_samples), "samples": startup_samples},
        "editor": {"median": _median_metrics(editor_samples), "samples": editor_samples},
        "welcome": {"median": _median_metrics(welcome_samples), "samples": welcome_samples},
    }
    if build_samples:
        report["build"] = {"median": _median_metrics(build_samples), "samples": build_samples}
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="采集 SuLang IDE 性能趋势基线")
    parser.add_argument("--samples", type=int, default=3, help="每组独立进程采样次数")
    parser.add_argument("--editor-lines", type=int, default=5000, help="大型编辑器源码行数")
    parser.add_argument("--output", type=Path, help="可选 JSON 报告路径")
    parser.add_argument("--include-build", action="store_true", help="使用随附 GCC 采集真实首次构建")
    parser.add_argument("--child", choices=("startup", "welcome", "editor", "build"), help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    if arguments.child:
        print(json.dumps(_child_sample(arguments.child, arguments.editor_lines), ensure_ascii=False))
        return 0
    try:
        report = collect_report(arguments.samples, arguments.editor_lines, include_build=arguments.include_build)
    except (OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        print(f"性能采集失败：{error}", file=sys.stderr)
        return 1
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if arguments.output:
        destination = arguments.output.resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
