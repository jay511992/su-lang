from __future__ import annotations

import platform as platform_module
import re
from importlib import metadata
from pathlib import Path

try:
    IDE_VERSION = metadata.version("sulang-ide")
except metadata.PackageNotFoundError:
    # 源码目录未安装为包时使用开发版本；发布包会从元数据读取唯一版本。
    IDE_VERSION = "0.1.0"
SUPPORTED_MODULE_API_VERSION = "1.0.0"
SUPPORTED_MANIFEST_VERSIONS = (1, 2)

_VERSION_PATTERN = re.compile(
    r"^[vV]?(?P<release>\d+(?:\.\d+){0,3})(?P<suffix>[-+][0-9A-Za-z.-]+)?$"
)
_SPECIFIER_PATTERN = re.compile(r"^(?P<operator>~=|==|!=|>=|<=|>|<)?(?P<version>.+)$")


def _parse_version(value: str) -> tuple[tuple[int, ...], str]:
    """解析支持库使用的轻量语义版本；范围比较只接受数字版本段。"""
    match = _VERSION_PATTERN.fullmatch(value.strip())
    if match is None:
        raise ValueError(f"版本格式无效：{value}")
    release = tuple(int(part) for part in match.group("release").split("."))
    return release, (match.group("suffix") or "").casefold()


def _compare_versions(left: str, right: str) -> int:
    left_release, left_suffix = _parse_version(left)
    right_release, right_suffix = _parse_version(right)
    length = max(len(left_release), len(right_release))
    normalized_left = left_release + (0,) * (length - len(left_release))
    normalized_right = right_release + (0,) * (length - len(right_release))
    if normalized_left != normalized_right:
        return -1 if normalized_left < normalized_right else 1
    if left_suffix == right_suffix:
        return 0
    # 无后缀的正式版本高于同版本号的预发布版本。
    if not left_suffix:
        return 1
    if not right_suffix:
        return -1
    return -1 if left_suffix < right_suffix else 1


def validate_version_specifier(specifier: str) -> None:
    """校验逗号分隔的版本范围，例如 ``>=1.2,<2.0``。"""
    value = specifier.strip()
    if not value:
        return
    for clause in value.split(","):
        match = _SPECIFIER_PATTERN.fullmatch(clause.strip())
        if match is None:
            raise ValueError(f"版本范围无效：{specifier}")
        version = match.group("version").strip()
        if version.endswith(".*") and (match.group("operator") or "==") == "==":
            _parse_version(version[:-2])
            continue
        _parse_version(version)


def version_matches(version: str, specifier: str) -> bool:
    """判断版本是否满足范围；空范围表示不限制。"""
    validate_version_specifier(specifier)
    if not specifier.strip():
        return True
    for clause in specifier.split(","):
        match = _SPECIFIER_PATTERN.fullmatch(clause.strip())
        if match is None:  # pragma: no cover - 已由 validate_version_specifier 拦截
            return False
        operator = match.group("operator") or "=="
        expected = match.group("version").strip()
        if expected.endswith(".*") and operator == "==":
            prefix = _parse_version(expected[:-2])[0]
            actual = _parse_version(version)[0]
            matched = actual[:len(prefix)] == prefix
        else:
            comparison = _compare_versions(version, expected)
            matched = {
                "==": comparison == 0,
                "!=": comparison != 0,
                ">=": comparison >= 0,
                "<=": comparison <= 0,
                ">": comparison > 0,
                "<": comparison < 0,
            }.get(operator, False)
            if operator == "~=":
                expected_release = _parse_version(expected)[0]
                if len(expected_release) <= 2:
                    upper = [expected_release[0] + 1, 0]
                else:
                    upper = [expected_release[0], expected_release[1] + 1]
                matched = comparison >= 0 and _compare_versions(
                    version,
                    ".".join(str(part) for part in upper),
                ) < 0
        if not matched:
            return False
    return True


def normalize_platform(target_platform: str, operating_system: str | None = None) -> str:
    """把 IDE 平台名规范化为支持库清单使用的系统标识。"""
    platform_name = target_platform.strip().casefold()
    system_name = (operating_system or platform_module.system()).strip().casefold()
    system_aliases = {"win32": "windows", "darwin": "macos"}
    architecture_aliases = {
        "win32": "x86",
        "x86": "x86",
        "i386": "x86",
        "i686": "x86",
        "x64": "x64",
        "amd64": "x64",
        "arm64": "arm64",
        "aarch64": "arm64",
    }
    if "-" in platform_name:
        return platform_name
    system_id = system_aliases.get(system_name, system_name)
    architecture = architecture_aliases.get(platform_name, platform_name)
    return f"{system_id}-{architecture}" if system_id and architecture else platform_name


def detect_toolchain(
    compiler: str,
    *,
    uses_dui: bool = False,
    operating_system: str | None = None,
) -> str:
    """根据项目编译器配置返回稳定工具链标识。"""
    name = Path(compiler).name.casefold()
    if "-w64-mingw32-clang++" in name:
        return "llvm-mingw"
    system_name = (operating_system or platform_module.system()).strip().casefold()
    if name in {"cl", "cl.exe", "clang-cl", "clang-cl.exe"}:
        return "unsupported"
    if "clang" in name:
        return "clang"
    if "mingw" in compiler.casefold():
        return "mingw"
    if name in {"gcc", "gcc.exe", "g++", "g++.exe", "c++", "c++.exe"}:
        return "mingw" if system_name in {"windows", "win32"} else "gcc"
    if not name:
        return "llvm-mingw" if system_name in {"windows", "win32"} else "gcc"
    return name.removesuffix(".exe")


def compatibility_issues(
    *,
    manifest_version: int = 1,
    api_version: str = "1.0.0",
    ide_version: str = "",
    abi: str = "",
    systems: tuple[str, ...] = (),
    toolchains: tuple[str, ...] = (),
    configurations: tuple[str, ...] = (),
    target_platform: str,
    configuration: str,
    toolchain: str,
    operating_system: str | None = None,
) -> list[str]:
    """统一检查支持库清单或项目引用与当前构建环境的兼容性。"""
    issues: list[str] = []
    if manifest_version not in SUPPORTED_MANIFEST_VERSIONS:
        issues.append(f"不支持清单版本 {manifest_version}")
    try:
        supported_api = _parse_version(SUPPORTED_MODULE_API_VERSION)[0]
        requested_api = _parse_version(api_version)[0]
        if requested_api[0] != supported_api[0] or _compare_versions(api_version, SUPPORTED_MODULE_API_VERSION) > 0:
            issues.append(f"需要支持库 API {api_version}，IDE 仅支持 {SUPPORTED_MODULE_API_VERSION}")
    except ValueError as error:
        issues.append(str(error))
    if ide_version:
        try:
            if not version_matches(IDE_VERSION, ide_version):
                issues.append(f"需要 IDE 版本 {ide_version}，当前为 {IDE_VERSION}")
        except ValueError as error:
            issues.append(str(error))
    normalized_system = normalize_platform(target_platform, operating_system)
    supported_systems = {value.casefold() for value in systems}
    if supported_systems and not ({"native", target_platform.casefold(), normalized_system} & supported_systems):
        issues.append(f"不支持目标平台 {target_platform}")
    normalized_toolchain = toolchain.casefold()
    if toolchains and normalized_toolchain not in {value.casefold() for value in toolchains}:
        issues.append(f"不支持工具链 {toolchain}")
    if configurations and configuration.casefold() not in {value.casefold() for value in configurations}:
        issues.append(f"不支持构建配置 {configuration}")
    abi_name = abi.casefold()
    if abi_name == "msvc" and normalized_toolchain != "msvc":
        issues.append(f"ABI msvc 与工具链 {toolchain} 不兼容")
    elif abi_name == "llvm-mingw" and normalized_toolchain != "llvm-mingw":
        issues.append(f"ABI llvm-mingw 与工具链 {toolchain} 不兼容")
    elif abi_name == "itanium" and normalized_toolchain not in {"mingw", "gcc", "clang"}:
        issues.append(f"ABI itanium 与工具链 {toolchain} 不兼容")
    return issues
