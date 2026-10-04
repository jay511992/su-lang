"""编辑状态、类型页面、补全和调用校验的可重复规模基准。"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import tempfile
import time
import tracemalloc
from copy import deepcopy
from pathlib import Path


def measure(operation, samples=7):
    """计时和内存分开采样，避免 tracemalloc 放大热点的相对耗时。"""
    values = []
    for _ in range(samples):
        start = time.perf_counter()
        operation()
        values.append((time.perf_counter() - start) * 1000)
    tracemalloc.start()
    operation()
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"p50_ms": round(statistics.median(values), 3),
            "p95_ms": round(sorted(values)[math.ceil(samples * 0.95) - 1], 3),
            "peak_mib": round(peak / 1048576, 3), "samples_ms": [round(value, 3) for value in values]}


def collect():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from model.ast import Assembly, Program, Statement, Subroutine, TypeDefinition, Variable
    from modules.call_validation import extract_calls, validate_function_calls
    from state.document import ProjectDocument
    from ui.completion import _COMPLETION_MODEL_CACHE, SmartCompleter
    from ui.declaration_file_page import DeclarationFilePage

    app = QApplication.instance() or QApplication([])
    document = ProjectDocument(Program(assemblies=[Assembly(name="Main", subroutines=[
        Subroutine(name=f"Routine{index}", statements=[Statement(text="打印输出（1）") for _ in range(20)])
        for index in range(100)
    ])]))

    def commits():
        for index in range(50):
            document.commit("基准", lambda program, value=index: setattr(program, "description", str(value)))

    report = {"commit_50_100x20": measure(commits),
              "dirty_early_difference_50_100x20": measure(lambda: [document._refresh_dirty_state() for _ in range(50)]),
              "calls_100x20": measure(lambda: validate_function_calls(document.program)),
              "nested_calls_64": measure(lambda: extract_calls("f(" * 64 + "1" + ")" * 64)),
              "wide_calls_2000": measure(lambda: extract_calls(" + ".join("f(1)" for _ in range(2000))))}
    document._mark_clean()
    report["dirty_equal_50_100x20"] = measure(lambda: [document._refresh_dirty_state() for _ in range(50)])
    document.program.assemblies[-1].subroutines[-1].statements[-1].text = "打印输出（2）"
    report["dirty_late_difference_50_100x20"] = measure(lambda: [document._refresh_dirty_state() for _ in range(50)])
    report["history_copy_50"] = measure(lambda: deepcopy(document.history))
    # 保存负载独立于提交负载，明确记录为 100 × 50 条语句。
    for routine in document.program.all_subroutines():
        routine.statements = [Statement(text="打印输出（1）") for _ in range(50)]
    with tempfile.TemporaryDirectory(prefix="sulang-save-benchmark-") as directory:
        target = Path(directory) / "benchmark.suproj"
        report["save_initial_100x50"] = measure(lambda: document.save(target, validate=False), samples=1)
        report["save_unchanged_100x50"] = measure(lambda: document.save(target, validate=False))

    entries = [(f"Function{i}", f"Function{i}", "函数", "函数说明", (f"Function{i}",), True,
                "基准库", f"Function{i} ()", -1, "详细说明\n参数：整数型") for i in range(3000)]

    def completion():
        _COMPLETION_MODEL_CACHE.clear()
        completer = SmartCompleter()
        completer.set_completion_entries(entries)
        completer.deleteLater()
        app.processEvents()

    report["completion_cold_3000"] = measure(completion)
    type_document = ProjectDocument.create_default()
    type_document.program.assemblies[0].type_definitions = [
        TypeDefinition(name=f"Type{index}", members=[Variable(name=f"m{row}") for row in range(4)])
        for index in range(100)
    ]
    counts = []

    def types_page():
        page = DeclarationFilePage(type_document, type_document.code_file_for_kind("types").id)
        page.resize(900, 600)
        page.show()
        app.processEvents()
        counts.append(len(page.tables))
        page.close()
        page.deleteLater()
        app.processEvents()

    report["types_100x4"] = measure(types_page, samples=3)
    report["types_100x4"]["table_counts"] = counts
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = json.dumps(collect(), ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
