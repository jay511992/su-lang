"""用项目随附的 x64 MSVC 编译独立的 DUI 设计宿主。"""

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler.designer_scene import HOST_NAME
from compiler.msvc_bundle import portable_msvc_environment

ROOT = Path(__file__).resolve().parents[1]
HOST = ROOT / "tools" / HOST_NAME


def build() -> None:
    bundle = ROOT / "tools" / "msvc"
    env, error = portable_msvc_environment(bundle, "x64", dict(os.environ))
    if error:
        raise RuntimeError(error)
    cl = bundle / "compiler/bin/HostX64/x64/cl.exe"
    dui = ROOT / "third_party/duilib/DuiLib"
    sources = sorted([*dui.rglob("*.cpp"), *dui.rglob("*.c")])
    if not sources:
        raise FileNotFoundError(dui)
    flags = [str(cl), "/nologo", "/EHsc", "/MT", "/O1", "/Gy", "/DNDEBUG", "/DUNICODE", "/D_UNICODE",
             "/DUILIB_STATIC", "/D_HAS_STD_BYTE=0", "/D_CRT_SECURE_NO_WARNINGS", "/D_WIN32_WINNT=0x0601",
             "/wd4091", "/wd4819", f"/I{dui}"]
    libs = "user32 gdi32 gdiplus comctl32 ole32 oleaut32 uuid advapi32 shell32 shlwapi winmm msimg32 comdlg32 imm32 version"
    with TemporaryDirectory(dir=HOST.parent) as directory:
        work = Path(directory)
        subprocess.run([*flags, "/MP", "/std:c++17", "/c", *sources], cwd=work, env=env, check=True)
        subprocess.run([
            *flags, "/std:c++20", "/utf-8", "/wd4828", f"/I{ROOT / 'lib/dui_sdk/include'}",
            Path(__file__).with_name("dui_designer.cpp"), *sorted(work.glob("*.obj")),
            f"/Fe:{HOST.name}", "/link", "/OPT:REF", "/OPT:ICF", *[f"{lib}.lib" for lib in libs.split()],
        ], cwd=work, env=env, check=True)
        (work / HOST.name).replace(HOST)


if __name__ == "__main__":
    build()
