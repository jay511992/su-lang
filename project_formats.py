from __future__ import annotations

from pathlib import Path

SOURCE_SUFFIX = ".su"
PROJECT_SUFFIX = ".suproj"
MODULE_SUFFIX = ".sumod"

MODULE_SUFFIXES = {MODULE_SUFFIX}


def is_source_path(path: str | Path) -> bool:
    return Path(path).suffix.casefold() == SOURCE_SUFFIX


def is_project_path(path: str | Path) -> bool:
    return Path(path).suffix.casefold() == PROJECT_SUFFIX


def is_module_path(path: str | Path) -> bool:
    return Path(path).suffix.casefold() in MODULE_SUFFIXES


def project_path(path: str | Path) -> Path:
    value = Path(path)
    return value if is_project_path(value) else value.with_suffix(PROJECT_SUFFIX)


def source_path(path: str | Path) -> Path:
    value = Path(path)
    return value if is_source_path(value) else value.with_suffix(SOURCE_SUFFIX)


