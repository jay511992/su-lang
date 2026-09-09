from __future__ import annotations

import os
from pathlib import Path
import shutil

from model.build_configuration import BuildConfiguration


def process_environment(overrides: dict[str, str]) -> dict[str, str]:
    environment = dict(os.environ)
    for name, value in overrides.items():
        if os.name == "nt":
            environment = {key: current for key, current in environment.items() if key.casefold() != name.casefold()}
        environment[name] = value
    return environment


def resolve_executable(command: str, project_root: str | Path, environment: dict[str, str]) -> str:
    if not command:
        return ""
    root = Path(project_root).resolve()
    candidate = Path(command)
    if candidate.is_absolute() or candidate.parent != Path("."):
        candidate = candidate if candidate.is_absolute() else root / candidate
        return str(candidate.resolve()) if candidate.is_file() else ""
    path = next((value for key, value in environment.items() if key.casefold() == "path"), "")
    entries = [str((root / entry).resolve()) if not Path(entry).is_absolute() else entry
               for entry in path.split(os.pathsep) if entry]
    return shutil.which(command, path=os.pathsep.join(entries)) or ""


def environment_report(configuration: BuildConfiguration, project_root: str | Path) -> list[str]:
    configuration.validate()
    environment = process_environment(configuration.environment)
    cmake = resolve_executable(configuration.cmake_path, project_root, environment)
    lines = [f"CMake：{cmake or '未找到，请配置 CMake 路径'}",
             f"生成器：{configuration.cmake_generator}",
             f"目标：{configuration.name} · {configuration.platform}"]
    if configuration.compiler:
        compiler = resolve_executable(configuration.compiler, project_root, environment)
        lines.append(f"C++ 编译器：{compiler or '未找到配置的编译器'}")
    else:
        lines.append("C++ 编译器：由生成器选择；是否可用以 CMake 配置结果为准")
    debugger = resolve_executable(configuration.debugger, project_root, environment) if configuration.debugger else ""
    lines.append(f"调试器：{debugger or ('未配置' if not configuration.debugger else '未找到')}")
    lines.extend(["断点/单步/变量：需要配置 GDB 或 LLDB MI 调试器",
                  "检测仅检查路径，不执行工具、不安装组件、不修改系统环境。"])
    return lines
