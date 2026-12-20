"""验证无 MSVC 的 LLVM-MinGW 支持库与 DUI 编译，不发布或替换既有库。"""

import argparse
import concurrent.futures
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    arguments = parser.parse_args()
    toolchain = arguments.toolchain.resolve()
    results = []
    # 去掉开发人员环境，防止探针无意间使用 MSVC 的 INCLUDE/LIB。
    environment = {key: value for key, value in os.environ.items()
                   if key.casefold() not in {"include", "lib", "libpath", "vcinstalldir", "vctoolsinstalldir"}}
    environment["PATH"] = str(toolchain / "bin") + os.pathsep + str(Path(os.environ["SystemRoot"]) / "System32")
    with tempfile.TemporaryDirectory(prefix="sulang-llvm-mingw-") as temporary:
        work = Path(temporary)

        def run(label, command, folder):
            completed = subprocess.run([str(item) for item in command], cwd=folder, env=environment,
                                       stdin=subprocess.DEVNULL, capture_output=True, timeout=180, check=False)
            entry = {"label": label, "code": completed.returncode,
                     "output": (completed.stdout + completed.stderr).decode("utf-8", errors="replace")[-16000:]}
            print(label, completed.returncode, flush=True)
            return entry

        for arch in ("x86_64", "i686"):
            compiler = toolchain / "bin" / f"{arch}-w64-mingw32-clang++.exe"
            flags = [compiler, "-std=c++20", "-O0", "-g", "-DNOMINMAX", "-DUNICODE", "-D_UNICODE"]
            for name in ("testlib", "core_support", "ext_support_1", "dui"):
                folder = work / arch / name
                folder.mkdir(parents=True)
                base = ROOT / "lib" / name
                include = base / "include"
                source_root = base / "src"
                extra = []
                if name == "dui":
                    source_root = ROOT / "third_party/duilib/DuiLib"
                    include = source_root
                    extra = ["-std=c++17", "-DUILIB_STATIC", "-D_HAS_STD_BYTE=0", "-fms-extensions", "-Wno-everything"]
                sources = sorted([*source_root.rglob("*.cpp"), *source_root.rglob("*.c")])
                def compile_source(source, arch=arch, name=name, flags=flags, extra=extra, include=include, folder=folder):
                    return run(f"{arch}/{name}/{source.name}",
                               [*flags, *extra, "-I" + str(include), "-c", source,
                                "-o", folder / (source.stem + ".o")], folder)
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                    entries = list(pool.map(compile_source, sources))
                results.extend(entries)
                if name != "dui" and entries and all(item["code"] == 0 for item in entries):
                    results.append(run(f"{arch}/{name}/archive", [toolchain / "bin/llvm-ar.exe", "rcs",
                                       folder / (name + ".a"), *folder.glob("*.o")], folder))
    arguments.report.parent.mkdir(parents=True, exist_ok=True)
    arguments.report.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
