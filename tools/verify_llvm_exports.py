"""定向验证 LLVM 双架构 CMake 导出和直接构建缓存，不修改用户工程。"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from compiler.build_manager import BuildManager
from model.ast import Statement
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from modules.manifest import ModuleManifest


def run(command, cwd, environment):
    result = subprocess.run(command, cwd=cwd, env=environment, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=240, check=False)
    if result.returncode:
        raise RuntimeError(" ".join(map(str, command)) + "\n" + result.stdout[-4000:] + result.stderr[-4000:])
    return result.stdout


def verify(*, extended=False):
    cmake = shutil.which("cmake")
    ninja = ROOT / ".venv/Scripts/ninja.exe"
    if not cmake or not ninja.is_file():
        raise RuntimeError("需要 CMake 和虚拟环境中的 Ninja")
    environment = dict(os.environ)
    environment["PATH"] = str(ROOT / "tools/llvm/bin") + os.pathsep + environment.get("PATH", "")
    records = []
    with tempfile.TemporaryDirectory(prefix="sulang-llvm-exports-") as directory:
        temporary = Path(directory)
        for platform, triple in (("x64", "x86_64"), ("Win32", "i686")):
            compiler = ROOT / f"tools/llvm/bin/{triple}-w64-mingw32-clang++.exe"
            templates = ("console_libraries", "module") if extended else (
                "console", "static_library", "dynamic_library", "window")
            for template in templates:
                project_template = "console" if template == "console_libraries" else template
                project = create_project(project_template, name="ExportProbe")
                if template == "console_libraries":
                    project.module_references = [
                        ModuleManifest.load(ROOT / f"lib/{name}/{name}.sulib").to_reference()
                        for name in ("testlib", "core_support", "ext_support_1")
                    ]
                    next(project.all_subroutines()).statements = [
                        Statement(text='返回 (两数相加 (取文本长度 ("中文"), 文本_取长度ex ("abc")))'),
                    ]
                folder = temporary / f"{platform}-{template}"
                folder.mkdir()
                generated, _ = BuildManager().generate(project, folder, BuildConfiguration(platform=platform))
                generated.write_to(folder)
                flags = [
                    cmake, "-S", str(folder), "-B", str(folder / "build"), "-G", "Ninja",
                    f"-DCMAKE_MAKE_PROGRAM={ninja.as_posix()}", f"-DCMAKE_CXX_COMPILER={compiler.as_posix()}",
                    f"-DCMAKE_C_COMPILER={compiler.with_name(compiler.name.replace('clang++', 'clang')).as_posix()}",
                    f"-DCMAKE_RC_COMPILER={compiler.with_name(triple + '-w64-mingw32-windres.exe').as_posix()}",
                    "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_EXE_LINKER_FLAGS=-static",
                    "-DCMAKE_SHARED_LINKER_FLAGS=-static",
                ]
                started = perf_counter()
                run(flags, folder, environment)
                run([cmake, "--build", str(folder / "build"), "-j", "4"], folder, environment)
                records.append({"kind": "cmake", "platform": platform, "template": template,
                                "seconds": round(perf_counter() - started, 3)})
                if template == "console_libraries":
                    executable = next((folder / "build").glob("*.exe"))
                    execution = subprocess.run([str(executable)], capture_output=True, timeout=15, check=False)
                    if execution.returncode != 5:
                        raise RuntimeError(f"支持库调用结果错误：{execution.returncode}")
            if extended:
                folder = temporary / f"module-package-{platform}"
                folder.mkdir()
                program = create_project("module", name="ModuleProbe")
                result = BuildManager().build(program, folder, BuildConfiguration(name="Release", platform=platform))
                if not result.success:
                    raise RuntimeError(result.output[-4000:])
                manifests = list(folder.rglob("*.sulib"))
                if len(manifests) != 1:
                    raise RuntimeError(f"模块清单数量错误：{manifests}")
                manifest = ModuleManifest.load(manifests[0])
                if manifest.abi != "llvm-mingw" or manifest.diagnostics():
                    raise RuntimeError(f"模块清单错误：{manifest.diagnostics()}")
                exported = next(item for item in manifest.parse_symbols().functions
                                if item.display_name == "_启动子程序")
                host = manifest.root / "host.cpp"
                host.write_text(
                    "\n".join(f'#include "{header}"' for header in manifest.headers)
                    + f"\nint main() {{ return {exported.name}(); }}\n", encoding="utf-8")
                executable = manifest.root / "host.exe"
                run([str(compiler), "-std=c++20", "-static", str(host),
                     *(str(manifest.root / name) for name in manifest.libraries),
                     "-o", str(executable)], manifest.root, environment)
                run([str(executable)], manifest.root, environment)
                records.append({"kind": "module-package", "platform": platform, "abi": manifest.abi})
                for profile in ("Release", "RelWithDebInfo", "MinSizeRel"):
                    console = create_project("console", name="OptimizedProbe")
                    next(console.all_subroutines()).statements = [Statement(text="返回 (37)")]
                    result = BuildManager().build(
                        console, temporary / f"optimized-{platform}-{profile}",
                        BuildConfiguration(name=profile, platform=platform))
                    if not result.success or result.output_path is None:
                        raise RuntimeError(result.output[-4000:])
                    process = subprocess.run([str(result.output_path)], capture_output=True,
                                             timeout=15, check=False)
                    if process.returncode != 37:
                        raise RuntimeError(f"优化配置退出码错误：{process.returncode}")
                    records.append({"kind": "optimized-runtime", "platform": platform, "profile": profile})
                continue
            for template in ("console", "window"):
                folder = temporary / f"cache-{platform}-{template}"
                folder.mkdir()
                program = create_project(template, name="CacheProbe")
                manager = BuildManager()
                config = BuildConfiguration(platform=platform)
                for label in ("cold", "unchanged", "edited"):
                    if label == "edited":
                        if template == "window":
                            program.forms[0].title = "Changed"
                        else:
                            next(program.all_subroutines()).statements.insert(0, Statement(text="打印输出 (1)"))
                    started = perf_counter()
                    result = manager.build(program, folder, config)
                    if not result.success:
                        raise RuntimeError(result.output[-4000:])
                    records.append({"kind": "cache", "platform": platform, "template": template,
                                    "phase": label, "seconds": round(perf_counter() - started, 3),
                                    "summary": result.output.splitlines()[0]})
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extended", action="store_true", help="只验证三库组合与模块构建打包")
    args = parser.parse_args()
    print(json.dumps(verify(extended=args.extended), ensure_ascii=False, indent=2))
