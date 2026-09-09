from __future__ import annotations

from pathlib import Path


SOURCE_SUFFIX = ".su"
PROJECT_SUFFIX = ".suproj"
MODULE_SUFFIX = ".sumod"
INDEX_SUFFIX = ".suindex.sqlite"

LEGACY_SOURCE_SUFFIX = ".e"
LEGACY_PROJECT_SUFFIX = ".eproj"
LEGACY_INDEX_SUFFIX = ".eindex.sqlite"

SOURCE_SUFFIXES = {SOURCE_SUFFIX, LEGACY_SOURCE_SUFFIX}
PROJECT_SUFFIXES = {PROJECT_SUFFIX, LEGACY_PROJECT_SUFFIX}
MODULE_SUFFIXES = {MODULE_SUFFIX}


def is_source_path(path: str | Path) -> bool:
    return Path(path).suffix.casefold() in SOURCE_SUFFIXES


def is_project_path(path: str | Path) -> bool:
    return Path(path).suffix.casefold() in PROJECT_SUFFIXES


def is_module_path(path: str | Path) -> bool:
    return Path(path).suffix.casefold() in MODULE_SUFFIXES


def is_legacy_project_path(path: str | Path) -> bool:
    return Path(path).suffix.casefold() == LEGACY_PROJECT_SUFFIX


def project_path(path: str | Path, default_suffix: str = PROJECT_SUFFIX) -> Path:
    value = Path(path)
    if value.suffix.casefold() in PROJECT_SUFFIXES:
        return value
    if value.suffix.casefold() in SOURCE_SUFFIXES:
        return value.with_suffix(LEGACY_PROJECT_SUFFIX if value.suffix.casefold() == LEGACY_SOURCE_SUFFIX else PROJECT_SUFFIX)
    return value.with_suffix(default_suffix)


def source_suffix_for_project(path: str | Path) -> str:
    return LEGACY_SOURCE_SUFFIX if is_legacy_project_path(path) else SOURCE_SUFFIX


def source_path(path: str | Path, suffix: str | None = None) -> Path:
    value = Path(path)
    if value.suffix.casefold() in SOURCE_SUFFIXES:
        return value
    return value.with_suffix(suffix or SOURCE_SUFFIX)


def index_path(path: str | Path) -> Path:
    project = project_path(path)
    suffix = LEGACY_INDEX_SUFFIX if is_legacy_project_path(project) else INDEX_SUFFIX
    return project.with_suffix(suffix)
