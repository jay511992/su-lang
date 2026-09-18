"""MFC 组件支持库运行时。

组件清单只描述设计期元数据。源码和静态库由宿主直接编译/链接；动态库通过
``SuMfcGetComponentApi`` 导出的 C ABI 进入 IDE，避免跨 DLL 传递 C++/STL 类型。
"""

from __future__ import annotations

import ctypes
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from modules.manifest import ModuleManifest

ABI_VERSION = 1


class RuntimeLoadError(RuntimeError):
    """组件 ABI 加载或校验失败。"""


class _ComponentInfo(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("display_name", ctypes.c_char_p), ("version", ctypes.c_char_p)]


# SDK 明确使用 __cdecl，不能使用 Windows 默认的 stdcall 回调包装。
_EventSink = ctypes.CFUNCTYPE(
    None,
    ctypes.c_void_p,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_void_p,
)


class _ComponentApi(ctypes.Structure):
    _fields_ = [
        ("abi_version", ctypes.c_uint32),
        ("sdk_version", ctypes.c_uint32),
        ("library_id", ctypes.c_char_p),
        ("library_version", ctypes.c_char_p),
        ("component_count", ctypes.c_uint32),
        ("component_info", ctypes.CFUNCTYPE(ctypes.POINTER(_ComponentInfo), ctypes.c_uint32)),
        ("create", ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_int32)),
        ("get_hwnd", ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)),
        ("set_bounds", ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32)),
        ("set_property", ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p)),
        ("call_method", ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t)),
        ("set_event_sink", ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, _EventSink, ctypes.c_void_p)),
        ("destroy", ctypes.CFUNCTYPE(None, ctypes.c_void_p)),
    ]


@dataclass(frozen=True, slots=True)
class RuntimeComponentInfo:
    key: str
    display_name: str
    version: str


@dataclass(slots=True)
class MfcComponentRuntime:
    """一个已加载的支持库运行时句柄。"""

    manifest: ModuleManifest
    path: Path
    _library: object
    _api: _ComponentApi
    _callbacks: dict[int, object] = field(default_factory=dict)

    @property
    def library_id(self) -> str:
        return _decode(self._api.library_id)

    @property
    def library_version(self) -> str:
        return _decode(self._api.library_version)

    def components(self) -> tuple[RuntimeComponentInfo, ...]:
        result: list[RuntimeComponentInfo] = []
        for index in range(int(self._api.component_count)):
            info_ptr = self._api.component_info(index)
            if not info_ptr:
                continue
            info = info_ptr.contents
            result.append(RuntimeComponentInfo(_decode(info.key), _decode(info.display_name), _decode(info.version)))
        return tuple(result)

    def create(self, key: str, parent_hwnd: int, control_id: int) -> int:
        handle = self._api.create(key.encode("utf-8"), ctypes.c_void_p(parent_hwnd), control_id)
        return int(handle or 0)

    def hwnd(self, instance: int) -> int:
        return int(self._api.get_hwnd(ctypes.c_void_p(instance)) or 0)

    def set_bounds(self, instance: int, x: int, y: int, width: int, height: int) -> int:
        return int(self._api.set_bounds(ctypes.c_void_p(instance), x, y, width, height))

    def set_property(self, instance: int, name: str, value: object) -> int:
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return int(self._api.set_property(ctypes.c_void_p(instance), name.encode("utf-8"), payload))

    def call_method(self, instance: int, name: str, arguments: object = None) -> tuple[int, str]:
        payload = json.dumps(arguments if arguments is not None else {}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        result = ctypes.create_string_buffer(64 * 1024)
        status = int(self._api.call_method(ctypes.c_void_p(instance), name.encode("utf-8"), payload, result, len(result)))
        return status, result.value.decode("utf-8", errors="replace")

    def set_event_sink(self, instance: int, callback) -> int:
        """绑定事件回调；保存 CFUNCTYPE 对象避免被 Python 垃圾回收。"""
        def forward(handle, event_key, arguments_json, user_data):
            callback(int(handle or 0), _decode(event_key), _decode(arguments_json))

        native_callback = _EventSink(forward)
        self._callbacks[int(instance)] = native_callback
        return int(self._api.set_event_sink(ctypes.c_void_p(instance), native_callback, None))

    def destroy(self, instance: int) -> None:
        self._callbacks.pop(int(instance), None)
        self._api.destroy(ctypes.c_void_p(instance))


@dataclass(frozen=True, slots=True)
class RuntimePreparation:
    mode: str
    path: Path | None
    diagnostics: tuple[str, ...] = ()


def _decode(value: bytes | None) -> str:
    return value.decode("utf-8", errors="replace") if value else ""


class MfcComponentRuntimeLoader:
    """准备和加载 source/static/dynamic 三类组件实现。"""

    def prepare(self, manifest: ModuleManifest, *, cache_root: str | Path | None = None) -> RuntimePreparation:
        del cache_root  # 保留参数以兼容调用方；源码模式不会创建缓存运行时。
        mode = manifest.effective_component_mode
        explicit = manifest.resolved_component_runtime()
        if mode == "dynamic":
            candidate = explicit or self._find_dynamic_file(manifest)
            if candidate is None:
                return RuntimePreparation(mode, None, ())
            if not candidate.is_file():
                return RuntimePreparation(mode, candidate, (f"支持库 {manifest.id}：组件运行时不存在：{candidate}",))
            return RuntimePreparation(mode, candidate)
        # 源码和静态库由宿主工程直接编译/链接；IDE 不复制或偷偷生成适配 DLL。
        # 静态库如需设计期原生预览，应由发布者额外提供 dynamic 运行时支持库。
        return RuntimePreparation(mode, None, ())

    def load(self, manifest: ModuleManifest, *, cache_root: str | Path | None = None) -> MfcComponentRuntime:
        preparation = self.prepare(manifest, cache_root=cache_root)
        if preparation.mode != "dynamic":
            raise RuntimeLoadError(
                f"支持库 {manifest.id} 使用 {preparation.mode} 模式，构建时由宿主工程直接"
                f"{'编译源码' if preparation.mode == 'source' else '链接静态库'}，不能作为 DLL 加载"
            )
        if preparation.path is None:
            raise RuntimeLoadError(f"支持库 {manifest.id} 未声明可加载的组件运行时")
        if not preparation.path.is_file():
            raise RuntimeLoadError("；".join(preparation.diagnostics) or f"组件运行时不存在：{preparation.path}")
        if os.name != "nt":
            raise RuntimeLoadError("MFC 组件运行时只能在 Windows IDE 中加载")
        try:
            library = ctypes.CDLL(str(preparation.path))
            entry = getattr(library, manifest.component_entry or "SuMfcGetComponentApi")
            entry.restype = ctypes.POINTER(_ComponentApi)
            entry.argtypes = []
            api_ptr = entry()
        except (OSError, AttributeError) as error:
            raise RuntimeLoadError(f"加载支持库 {manifest.id} 失败：{error}") from error
        if not api_ptr:
            raise RuntimeLoadError(f"支持库 {manifest.id} 的组件入口返回空 API")
        api = api_ptr.contents
        if int(api.abi_version) != ABI_VERSION:
            raise RuntimeLoadError(f"支持库 {manifest.id} ABI 不兼容：需要 {ABI_VERSION}，实际 {api.abi_version}")
        if _decode(api.library_id) and _decode(api.library_id) != manifest.id:
            raise RuntimeLoadError(f"支持库 ID 不一致：清单为 {manifest.id}，运行时为 {_decode(api.library_id)}")
        return MfcComponentRuntime(manifest, preparation.path, library, api)

    @staticmethod
    def _find_dynamic_file(manifest: ModuleManifest) -> Path | None:
        for value in (*manifest.runtime_files, *manifest.libraries):
            path = manifest.resolve(value)
            if path.suffix.casefold() in {".dll", ".ocx"}:
                return path
        return None
