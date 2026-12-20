"""按项目目录协调 SuLang 实例，进程异常退出后由系统释放锁。"""

import hashlib
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def project_write_lock(root: Path) -> Iterator[None]:
    """同目录的不同清单可能共享源码。忙时立即返回，让界面提示用户重试。"""
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    busy = f"其他窗口正在读取或保存项目，请稍后重试：{root}"
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel.CreateMutexW
        create.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        create.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        key = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()
        # 只使用命名对象的独占创建语义，持有句柄即占用，禁止同线程重入。
        ctypes.set_last_error(0)
        handle = create(None, False, "Local\\SuLangProject-" + key)
        error = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(error)
        try:
            if error == 183:  # ERROR_ALREADY_EXISTS
                raise BlockingIOError(busy)
            yield
        finally:
            kernel.CloseHandle(handle)
    else:
        import fcntl

        fd = os.open(root, os.O_RDONLY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise BlockingIOError(busy) from error
            yield
        finally:
            os.close(fd)
