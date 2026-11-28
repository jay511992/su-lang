"""兼容入口：源码节点指纹已移至 :mod:`model.source_identity`。

指纹计算是纯数据规则，不依赖文件系统或存储实现；本模块保留原有导入路径，
避免调用方一次性失效。新代码请直接导入 ``model.source_identity``。
"""

from model.source_identity import (  # noqa: F401
    INDEX_VALUE_PREFIX,
    cpp_embed_fingerprint,
    cpp_embed_match_key,
    decode_index_value,
    encode_index_value,
    mask_index_values,
    name_fingerprint,
    name_match_key,
    normalize_statement_text,
    resource_fingerprint,
    resource_match_key,
    statement_fingerprint,
    statement_match_key,
    visible_value,
)
from model.source_identity import __all__ as _model_all

__all__ = list(_model_all)
