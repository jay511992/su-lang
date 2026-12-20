"""以 LLVM-MinGW 重编内置支持库，全部成功后才原子发布归档文件。"""

import argparse
import concurrent.futures
import os
import subprocess
import tempfile
from pathlib import Path

from compiler.build_manager import BuildManager

ROOT = Path(__file__).resolve().parents[1]


def build(toolchain: Path) -> None:
    toolchain = toolchain.resolve()
    environment = {key: value for key, value in os.environ.items()
                   if key.casefold() not in {"include", "lib", "libpath"}}
    environment["PATH"] = str(toolchain / "bin") + os.pathsep + str(Path(os.environ["SystemRoot"]) / "System32")
    outputs = []
    with tempfile.TemporaryDirectory(prefix="sulang-llvm-libraries-") as temporary:
        for arch, platform in (("x86_64", "x64"), ("i686", "Win32")):
            compiler = toolchain / "bin" / f"{arch}-w64-mingw32-clang++.exe"
            for name in ("testlib", "core_support", "ext_support_1"):
                base = ROOT / "lib" / name
                folder = Path(temporary) / platform / name
                folder.mkdir(parents=True)
                sources = sorted((base / "src").glob("*.cpp"))

                def compile_source(source, folder=folder, compiler=compiler, base=base):
                    command = [compiler, "-std=c++20", "-O2", "-DNOMINMAX", "-DUNICODE", "-D_UNICODE",
                               "-I" + str(base / "include"), "-c", source, "-o", folder / (source.stem + ".o")]
                    result = subprocess.run([str(item) for item in command], env=environment, capture_output=True, timeout=180, check=False)
                    if result.returncode:
                        raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(compile_source, sources))
                archive = folder / ("lib" + name + ".a")
                subprocess.run([str(toolchain / "bin/llvm-ar.exe"), "rcs", str(archive),
                                *[str(item) for item in folder.glob("*.o")]], env=environment, check=True)
                outputs.append((archive, base / "lib/llvm-mingw" / platform / archive.name))
                print(platform, name, "编译归档完成", flush=True)
        BuildManager.publish_build_outputs(outputs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", required=True, type=Path)
    build(parser.parse_args().toolchain)
