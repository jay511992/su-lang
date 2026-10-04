"""Agent 密钥存储；Windows 使用当前用户的系统凭据管理器。"""

from __future__ import annotations

import ctypes
import os
from ctypes import POINTER, Structure, byref, c_void_p, cast, string_at
from ctypes.wintypes import BOOL, DWORD, FILETIME, LPWSTR
from typing import Protocol

CREDENTIAL_TARGET = "SuLang/AgentPlugin/APIKey"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168
MAX_CREDENTIAL_BYTES = 2560


class CredentialError(RuntimeError):
    """系统凭据无法读取、保存或删除。"""


class CredentialStore(Protocol):
    def read(self) -> str: ...
    def write(self, secret: str) -> None: ...
    def delete(self) -> None: ...


class MemoryCredentialStore:
    """进程内凭据实现，供测试和显式的非持久化场景使用。"""

    def __init__(self, secret: str = ""):
        self.secret = secret

    def read(self) -> str:
        return self.secret

    def write(self, secret: str) -> None:
        self.secret = secret

    def delete(self) -> None:
        self.secret = ""


class _UnavailableCredentialStore:
    def read(self) -> str:
        return ""

    def write(self, secret: str) -> None:
        raise CredentialError("当前系统不支持 Windows 凭据管理器，API Key 未保存")

    def delete(self) -> None:
        return


class _CredentialAttribute(Structure):
    _fields_ = [
        ("Keyword", LPWSTR),
        ("Flags", DWORD),
        ("ValueSize", DWORD),
        ("Value", c_void_p),
    ]


class _Credential(Structure):
    _fields_ = [
        ("Flags", DWORD),
        ("Type", DWORD),
        ("TargetName", LPWSTR),
        ("Comment", LPWSTR),
        ("LastWritten", FILETIME),
        ("CredentialBlobSize", DWORD),
        ("CredentialBlob", c_void_p),
        ("Persist", DWORD),
        ("AttributeCount", DWORD),
        ("Attributes", POINTER(_CredentialAttribute)),
        ("TargetAlias", LPWSTR),
        ("UserName", LPWSTR),
    ]


class _WindowsCredentialApi:
    """隔离 ctypes 细节，便于验证错误和内存释放路径。"""

    def __init__(self):
        try:
            library = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        except (AttributeError, OSError) as error:
            raise CredentialError("无法加载 Windows 凭据管理器") from error
        credential_pointer = POINTER(_Credential)
        library.CredReadW.argtypes = [LPWSTR, DWORD, DWORD, POINTER(credential_pointer)]
        library.CredReadW.restype = BOOL
        library.CredWriteW.argtypes = [POINTER(_Credential), DWORD]
        library.CredWriteW.restype = BOOL
        library.CredDeleteW.argtypes = [LPWSTR, DWORD, DWORD]
        library.CredDeleteW.restype = BOOL
        library.CredFree.argtypes = [c_void_p]
        library.CredFree.restype = None
        self._library = library

    @staticmethod
    def _error(action: str) -> CredentialError:
        code = ctypes.get_last_error()
        return CredentialError(f"Windows 凭据管理器{action}失败（错误 {code}）")

    def read(self, target: str) -> bytes | None:
        pointer = POINTER(_Credential)()
        if not self._library.CredReadW(target, CRED_TYPE_GENERIC, 0, byref(pointer)):
            if ctypes.get_last_error() == ERROR_NOT_FOUND:
                return None
            raise self._error("读取")
        try:
            credential = pointer.contents
            if not credential.CredentialBlob or not credential.CredentialBlobSize:
                return b""
            return string_at(credential.CredentialBlob, credential.CredentialBlobSize)
        finally:
            self._library.CredFree(pointer)

    def write(self, target: str, value: bytes) -> None:
        buffer = ctypes.create_string_buffer(value)
        credential = _Credential()
        credential.Type = CRED_TYPE_GENERIC
        credential.TargetName = target
        credential.CredentialBlobSize = len(value)
        credential.CredentialBlob = cast(buffer, c_void_p)
        credential.Persist = CRED_PERSIST_LOCAL_MACHINE
        credential.UserName = "SuLang AI Agent"
        if not self._library.CredWriteW(byref(credential), 0):
            raise self._error("保存")

    def delete(self, target: str) -> None:
        if self._library.CredDeleteW(target, CRED_TYPE_GENERIC, 0):
            return
        if ctypes.get_last_error() != ERROR_NOT_FOUND:
            raise self._error("删除")


class WindowsCredentialStore:
    def __init__(self, target: str = CREDENTIAL_TARGET, *, api=None):
        self.target = target
        self._api = api if api is not None else _WindowsCredentialApi()

    def read(self) -> str:
        raw = self._api.read(self.target)
        if raw is None:
            return ""
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise CredentialError("Windows 凭据中的 API Key 编码无效，请重新保存") from error

    def write(self, secret: str) -> None:
        raw = secret.encode("utf-8")
        if not raw:
            self.delete()
            return
        if len(raw) > MAX_CREDENTIAL_BYTES:
            raise CredentialError(f"API Key 超过 Windows 凭据管理器的 {MAX_CREDENTIAL_BYTES} 字节限制")
        self._api.write(self.target, raw)

    def delete(self) -> None:
        self._api.delete(self.target)


def default_credential_store() -> CredentialStore:
    if os.name != "nt":
        return _UnavailableCredentialStore()
    try:
        return WindowsCredentialStore()
    except CredentialError:
        return _UnavailableCredentialStore()
