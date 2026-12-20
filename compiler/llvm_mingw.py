"""独立 LLVM-MinGW 构建后端，不加载 MSVC/Windows SDK 环境。"""

from pathlib import Path


def is_llvm_mingw(compiler: str) -> bool:
    name = Path(compiler).name.casefold()
    return name.endswith(("-w64-mingw32-clang++.exe", "-w64-mingw32-clang++"))


def build_commands(program, root, config, compiler, workspace, sources, output, definitions, module_flags):
    """逐源码编译 COFF 对象，再由 LLD/LLVM AR 统一链接归档。"""
    from model import project_metadata

    includes, directories, libraries, _ = module_flags
    directories = [item + ("/" + config.platform if item.endswith(("/llvm-mingw", "\\llvm-mingw")) else "")
                   for item in directories]
    tool_bin = Path(compiler).resolve().parent
    prefix = Path(compiler).name.split("-clang++")[0]
    flags = [compiler, "-std=c++20", "-fms-extensions", "-DNOMINMAX", "-DUNICODE", "-D_UNICODE",
             "-I.", *includes, *definitions]
    if config.name in {"Debug", "RelWithDebInfo"}:
        flags += ["-g", "-O0" if config.name == "Debug" else "-O2",
                  f"-fdebug-prefix-map={workspace.resolve()}={(root / config.output_dir).resolve()}"]
    else:
        flags += ["-Os" if config.name == "MinSizeRel" else "-O2", "-DNDEBUG"]
    compile_sources = list(sources)
    dui = project_metadata.ui_framework(program.metadata) == "dui"
    if dui:
        dui_root = Path(__file__).resolve().parents[1] / "third_party/duilib/DuiLib"
        flags += ["-DUILIB_STATIC", "-D_HAS_STD_BYTE=0", "-I" + str(dui_root),
                  "-I" + str(Path(__file__).resolve().parents[1] / "lib/dui_sdk/include")]
        # 上游遗留告警按类别收敛，保留其他诊断和全部错误。
        flags += ["-Wno-inconsistent-missing-override", "-Wno-nonportable-include-path", "-Wno-missing-declarations"]
        compile_sources += sorted([*dui_root.rglob("*.cpp"), *dui_root.rglob("*.c")])
        libraries += ["-l" + name for name in
                      ["user32", "gdi32", "gdiplus", "comctl32", "ole32", "oleaut32", "uuid", "advapi32", "shell32", "shlwapi", "winmm", "msimg32", "comdlg32", "imm32", "version"]]
    commands, objects = [], []
    for index, source in enumerate(compile_sources):
        obj = f"llvm_obj_{index}.o"
        commands.append([*flags, "-c", str(source), "-o", obj])
        objects.append(obj)
    resource = workspace / ("SuWin32Resources.rc" if project_metadata.ui_framework(program.metadata) == "win32" else "SuDuiResources.rc")
    if resource.is_file():
        commands.append([str(tool_bin / (prefix + "-windres.exe")), "-I", str(workspace),
                         "-i", resource.name, "-o", "llvm_resources.o"])
        objects.append("llvm_resources.o")
    target = project_metadata.target_kind(program.metadata)
    if target == "static":
        commands.append([str(tool_bin / "llvm-ar.exe"), "rcs", output.name, *objects])
    else:
        link = [compiler, "-static", *objects, *directories, *libraries, "-o", output.name]
        if target in {"shared", "module"}:
            link += ["-shared", f"-Wl,--out-implib,{output.with_suffix('.lib').name}"]
        elif project_metadata.subsystem(program.metadata) == "windows":
            link += ["-mwindows", "-municode"]
        commands.append(link)
    return commands
