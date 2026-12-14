"""项目文件格式版本号的唯一权威来源。

三层版本号语义不同，历史上分散在 ``model`` / ``storage`` 两处，迁移时容易漏改：

* :data:`SCHEMA_VERSION` —— ``Program`` AST 的 schema 版本（``program`` 字段）。
* :data:`PROJECT_STORE_VERSION` —— 单文件 ``.suproj`` 载荷版本（``ProjectStore`` 的 dump/load）。
* :data:`MANIFEST_VERSION` —— 项目清单文件的版本。

新增兼容分支时只在此处递增，并在对应加载器补充迁移路径；其它模块通过导入
引用，不再复制数值常量。
"""
from __future__ import annotations

from typing import Final

SCHEMA_VERSION: Final = 6
PROJECT_STORE_VERSION: Final = 2
MANIFEST_VERSION: Final = 8
