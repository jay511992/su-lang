"""项目文件格式版本号的唯一权威来源。

三层版本号语义不同，历史上分散在 ``model`` / ``storage`` 两处，迁移时容易漏改：

* :data:`SCHEMA_VERSION` —— ``Program`` AST 的 schema 版本（``program`` 字段）。
* :data:`PROJECT_STORE_VERSION` —— 自动保存草稿的完整项目快照版本。
* :data:`MANIFEST_VERSION` —— 项目清单文件的版本。

修改对应格式时在此处递增版本，其它模块通过导入引用。
"""
from __future__ import annotations

from typing import Final

SCHEMA_VERSION: Final = 6
PROJECT_STORE_VERSION: Final = 2
MANIFEST_VERSION: Final = 8
