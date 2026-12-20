"""IDE 客户端校验目录条目并匹配支持库版本。"""

import re

from modules.compatibility import compatibility_issues, validate_version_specifier, version_matches
from modules.manifest import ModuleManifest


def version_key(version: str) -> tuple[int, ...]:
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}", version):
        raise ValueError("请输入一至四段数字版本号，例如 1.2.0")
    parts = tuple(map(int, version.split(".")))
    return parts + (0,) * (4 - len(parts))


def requirements(manifest: ModuleManifest) -> dict:
    return {
        "manifest_version": manifest.manifest_version,
        "api_version": manifest.api_version,
        "ide_version": manifest.ide_version,
    }


def issues(item: dict) -> list[str]:
    return compatibility_issues(
        manifest_version=item["manifest_version"],
        api_version=item["api_version"],
        ide_version=item["ide_version"],
        target_platform="",
        configuration="",
        toolchain="",
    )


def validate_requirements(item: dict) -> None:
    if type(item.get("manifest_version")) is not int or not isinstance(item.get("ide_version"), str):
        raise ValueError("缺少清单或 IDE 版本信息")
    validate_version_specifier(item["ide_version"])
    if not isinstance(item.get("api_version"), str) or not item["api_version"]:
        raise ValueError("缺少支持库 API 版本信息")
    version_matches(item["api_version"], ">=0")


CATEGORIES = ("问题报告", "功能建议", "支持库问题", "其他")
STATES = ("待处理", "处理中", "已解决", "已关闭")
LIMITS = {"library": 128 << 20, "ide": 4 << 30}


def checked_text(value, limit: int, *, optional: bool = False) -> str:
    if not isinstance(value, str) or len(value) > limit or "\0" in value or not (optional or value.strip()):
        raise ValueError(f"请输入有效文本，最多 {limit} 个字符")
    value.encode("utf-8")
    return value.strip()


def validate_release(item: dict) -> None:
    if not isinstance(item, dict) or not {"kind", "key", "name", "version", "notes", "sha256", "size"} <= item.keys():
        raise ValueError("发布信息不完整")
    kind = item["kind"]
    key = item["key"]
    if kind not in LIMITS or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", key):
        raise ValueError("无效的发布类型或标识")
    if kind == "ide" and key != "sulang-ide":
        raise ValueError("IDE 标识无效")
    version_key(item["version"])
    if kind == "library":
        validate_requirements(item)
    checked_text(item["name"], 100)
    checked_text(item["notes"], 4000, optional=True)
    if not re.fullmatch("[a-f0-9]{64}", item["sha256"]):
        raise ValueError("发布摘要无效")
    if type(item["size"]) is not int or not 0 < item["size"] <= LIMITS[kind]:
        raise ValueError("发布包大小无效或超出限制")
