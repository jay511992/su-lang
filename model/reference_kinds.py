"""项目依赖的分类契约。

存储层继续使用 ``Program.module_references``，避免旧项目迁移；这里只按
生成器的真实消费方式把语言/项目参考、SuLang 模块和 C++ 构建依赖分开。
"""

from __future__ import annotations

REFERENCE_CATEGORY = "reference"
MODULE_CATEGORY = "module"
SUPPORT_LIBRARY_CATEGORY = "support_library"
NATIVE_DEPENDENCY_CATEGORY = "native_dependency"

CATEGORY_LABELS = {
    REFERENCE_CATEGORY: "项目参考",
    MODULE_CATEGORY: "模块引用",
    SUPPORT_LIBRARY_CATEGORY: "支持库引用",
    NATIVE_DEPENDENCY_CATEGORY: "C++依赖",
}

# 顺序同时用于项目树分组和新建对话框。
REFERENCE_KINDS = ("project",)
MODULE_KINDS = ("module_library",)
SUPPORT_LIBRARY_KINDS = ("static_library", "dynamic_library")
NATIVE_DEPENDENCY_KINDS = (
    "include_directory",
    "source_directory",
    "static_library",
    "dynamic_library",
    "package",
)
SUPPORTED_REFERENCE_KINDS = frozenset(
    (*REFERENCE_KINDS, *MODULE_KINDS, *SUPPORT_LIBRARY_KINDS, *NATIVE_DEPENDENCY_KINDS)
)

REFERENCE_KIND_LABELS = {
    "project": "项目引用",
    "module_library": "SuLang 模块库",
    "include_directory": "C++ 包含目录",
    "source_directory": "C++ 源码目录",
    "static_library": "C++ 静态库",
    "dynamic_library": "C++ 动态库",
    "package": "CMake 包",
}
MODULE_KIND_LABELS = {
    "module_library": "SuLang 模块库",
}
SUPPORT_LIBRARY_KIND_LABELS = {
    "static_library": "静态支持库",
    "dynamic_library": "动态支持库",
}


def reference_category(kind: str, module_id: str = "") -> str:
    """返回依赖的界面分类。

    ``module_library`` 是速语言源码模块；带 ``module_id`` 的静态/动态库
    是 C++ 封装的支持库；其余静态/动态库才是普通 C++ 依赖。
    """
    if kind == "module_library":
        return MODULE_CATEGORY
    if module_id.strip() and kind in SUPPORT_LIBRARY_KINDS:
        return SUPPORT_LIBRARY_CATEGORY
    if kind in REFERENCE_KINDS:
        return REFERENCE_CATEGORY
    return NATIVE_DEPENDENCY_CATEGORY


def reference_kind_label(kind: str, category: str) -> str:
    """按所属分类返回不会混淆支持库与原生库的名称。"""
    if category == MODULE_CATEGORY:
        return MODULE_KIND_LABELS.get(kind, REFERENCE_KIND_LABELS.get(kind, kind))
    if category == SUPPORT_LIBRARY_CATEGORY:
        return SUPPORT_LIBRARY_KIND_LABELS.get(kind, REFERENCE_KIND_LABELS.get(kind, kind))
    return REFERENCE_KIND_LABELS.get(kind, kind)


def kinds_for_category(category: str) -> tuple[str, ...]:
    """返回分类允许编辑的依赖类型。"""
    if category == REFERENCE_CATEGORY:
        return REFERENCE_KINDS
    if category == MODULE_CATEGORY:
        return MODULE_KINDS
    if category == SUPPORT_LIBRARY_CATEGORY:
        return SUPPORT_LIBRARY_KINDS
    if category == NATIVE_DEPENDENCY_CATEGORY:
        return NATIVE_DEPENDENCY_KINDS
    raise ValueError(f"未知的依赖分类：{category}")


def category_label(category: str) -> str:
    return CATEGORY_LABELS.get(category, CATEGORY_LABELS[NATIVE_DEPENDENCY_CATEGORY])
