"""源码节点稳定 ID 索引使用的不可逆指纹。

项目清单只保存这些指纹和节点 ID，不保存声明名称或语句正文。源码内容始终
以各个 ``.su`` 文件为唯一来源；载入时再用指纹把清单中的稳定 ID 绑定回 AST。
"""

from __future__ import annotations

from hashlib import sha256

INDEX_VALUE_PREFIX = "__sulang_source_identity__:"


def _digest(category: str, value: str) -> str:
    payload = f"{category}\0{value}".encode()
    return sha256(payload).hexdigest()


def encode_index_value(fingerprint: str) -> str:
    """把清单指纹编码为仅在载入阶段存在的占位值。"""
    return INDEX_VALUE_PREFIX + str(fingerprint)


def decode_index_value(value: str) -> str | None:
    """读取占位值中的指纹；普通源码值返回空。"""
    text = str(value)
    return text[len(INDEX_VALUE_PREFIX):] if text.startswith(INDEX_VALUE_PREFIX) else None


def name_fingerprint(name: str) -> str:
    """返回声明名称的不可逆指纹。"""
    return _digest("name", str(name).strip())


def name_match_key(name: str) -> str:
    """统一清单占位名称与真实源码名称的匹配键。"""
    return decode_index_value(name) or name_fingerprint(name)


def normalize_statement_text(text: str) -> str:
    """规范化语句排版差异，避免括号样式变化造成 ID 丢失。"""
    value = str(text).replace("（", "(").replace("）", ")")
    value = value.replace("，", ",").replace("＝", "=")
    return " ".join(value.split())


def statement_fingerprint(text: str) -> str:
    """返回语句正文的不可逆指纹。"""
    return _digest("statement", normalize_statement_text(text))


def statement_match_key(text: str) -> str:
    """统一清单占位语句与真实源码语句的匹配键。"""
    return decode_index_value(text) or statement_fingerprint(text)


def cpp_embed_fingerprint(mode: str, name: str, path: str) -> str:
    """返回 C++ 嵌入声明的不可逆指纹，不包含源码正文。"""
    value = "\0".join((str(mode).strip(), str(name).strip(), str(path).strip()))
    return _digest("cpp-embed", value)


def cpp_embed_match_key(mode: str, name: str, path: str) -> str:
    """统一清单占位嵌入与真实源码嵌入的匹配键。"""
    return decode_index_value(name) or cpp_embed_fingerprint(mode, name, path)


__all__ = [
    "cpp_embed_fingerprint",
    "cpp_embed_match_key",
    "decode_index_value",
    "encode_index_value",
    "name_fingerprint",
    "name_match_key",
    "normalize_statement_text",
    "statement_fingerprint",
    "statement_match_key",
]
