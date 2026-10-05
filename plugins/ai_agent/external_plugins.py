"""第三方 Agent 插件的清单校验和隔离 JSON 进程协议。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from plugins.ai_agent.external_tools import ToolCapability


class SignatureVerifier(Protocol):
    def verify(self, source: str, payload: bytes, signature: str) -> bool: ...


@dataclass(frozen=True)
class AgentPluginManifest:
    id: str
    title: str
    version: str
    api_version: int
    protocol_version: int
    source: str
    executable: str
    arguments: tuple[str, ...] = ()
    capabilities: tuple[ToolCapability, ...] = ()
    sha256: str = ""
    signature: str = ""

    @classmethod
    def from_dict(cls, value: dict) -> AgentPluginManifest:
        required = {"id", "title", "version", "api_version", "protocol_version", "source", "executable",
                    "sha256", "signature"}
        if not isinstance(value, dict) or not required.issubset(value):
            raise ValueError("外部 Agent 插件清单字段不完整")
        arguments = value.get("arguments", [])
        capabilities = value.get("capabilities", [])
        if not isinstance(arguments, list) or any(not isinstance(item, str) for item in arguments):
            raise ValueError("外部 Agent 插件参数无效")
        if not isinstance(capabilities, list):
            raise TypeError("外部 Agent 插件能力声明无效")
        try:
            capability_values = tuple(ToolCapability(item) for item in capabilities)
        except ValueError as error:
            raise ValueError("外部 Agent 插件能力声明无效") from error
        manifest = cls(
            str(value["id"]), str(value["title"]), str(value["version"]), int(value["api_version"]),
            int(value["protocol_version"]), str(value["source"]), str(value["executable"]),
            tuple(arguments), capability_values, str(value["sha256"]), str(value["signature"]),
        )
        manifest.validate()
        return manifest

    def validate(self) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,63}", self.id):
            raise ValueError("外部 Agent 插件标识无效")
        if not re.fullmatch(r"0|[1-9]\d*(?:\.\d+){2}(?:[-+][0-9A-Za-z.-]+)?", self.version):
            raise ValueError("外部 Agent 插件版本必须为 SemVer")
        if self.api_version != 1 or self.protocol_version != 1:
            raise ValueError("外部 Agent 插件接口版本不兼容")
        if not self.source.strip() or not self.executable.strip():
            raise ValueError("外部 Agent 插件必须声明来源和入口")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("外部 Agent 插件摘要无效")
        if not self.signature.strip():
            raise ValueError("外部 Agent 插件缺少签名")

    def signed_payload(self) -> bytes:
        return json.dumps({
            "id": self.id, "title": self.title, "version": self.version,
            "api_version": self.api_version, "protocol_version": self.protocol_version,
            "source": self.source, "executable": self.executable,
            "arguments": list(self.arguments), "capabilities": [item.value for item in self.capabilities],
            "sha256": self.sha256,
        }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass(frozen=True)
class VerifiedAgentPlugin:
    root: Path
    manifest: AgentPluginManifest
    executable: Path


def load_verified_plugin(root: Path, verifier: SignatureVerifier,
                         trusted_sources: set[str], *, expected_api: int = 1) -> VerifiedAgentPlugin:
    root = root.resolve(strict=True)
    manifest_path = root / "agent-plugin.json"
    if not manifest_path.is_file() or manifest_path.resolve().parent != root:
        raise ValueError("外部 Agent 插件缺少根目录清单")
    manifest = AgentPluginManifest.from_dict(json.loads(manifest_path.read_text(encoding="utf-8")))
    if manifest.api_version != expected_api or manifest.source not in trusted_sources:
        raise ValueError("外部 Agent 插件版本或来源未获信任")
    if not verifier.verify(manifest.source, manifest.signed_payload(), manifest.signature):
        raise ValueError("外部 Agent 插件签名校验失败")
    executable = (root / manifest.executable).resolve(strict=True)
    if root not in executable.parents or not executable.is_file():
        raise ValueError("外部 Agent 插件入口必须位于插件目录内")
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    if digest != manifest.sha256:
        raise ValueError("外部 Agent 插件文件摘要不匹配")
    return VerifiedAgentPlugin(root, manifest, executable)


@dataclass(frozen=True)
class PluginResponse:
    value: object
    truncated: bool = False


class ExternalAgentRunner:
    """一次请求一个子进程；IDE 只交换受限 JSON，不导出文档对象。"""

    def __init__(self, plugin: VerifiedAgentPlugin, *, timeout: float = 60, output_limit: int = 256_000):
        if not 1 <= timeout <= 600 or not 4096 <= output_limit <= 4_000_000:
            raise ValueError("外部 Agent 进程限制无效")
        self.plugin = plugin
        self.timeout = timeout
        self.output_limit = output_limit

    def request(self, payload: dict, allowed_capabilities: set[ToolCapability]) -> PluginResponse:
        denied = set(self.plugin.manifest.capabilities) - allowed_capabilities
        if denied:
            raise PermissionError("外部 Agent 请求包含未授权能力：" + "、".join(item.value for item in denied))
        request = {"protocol": 1, "capabilities": sorted(item.value for item in allowed_capabilities), "payload": payload}
        raw_request = json.dumps(request, ensure_ascii=False).encode("utf-8")
        if len(raw_request) > self.output_limit:
            raise ValueError("外部 Agent 请求超过大小限制")
        environment = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")
                       if key in os.environ}
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(
            (str(self.plugin.executable), *self.plugin.manifest.arguments),
            cwd=self.plugin.root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            env=environment,
        )
        try:
            stdout, _stderr = process.communicate(raw_request + b"\n", timeout=self.timeout)
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()
            raise TimeoutError("外部 Agent 进程超时") from error
        truncated = len(stdout) > self.output_limit
        if truncated:
            stdout = stdout[:self.output_limit]
        try:
            response = json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("外部 Agent 返回的 JSON 无效") from error
        if not isinstance(response, dict) or response.get("protocol") != 1:
            raise ValueError("外部 Agent 响应协议版本无效")
        if response.get("error"):
            raise ValueError("外部 Agent 执行失败")
        return PluginResponse(response.get("value"), truncated)


class ExternalAgentPluginRegistry:
    """只保存校验后的插件；卸载仅移除进程入口，不接触活动项目。"""

    def __init__(self, verifier: SignatureVerifier, trusted_sources: set[str]):
        self.verifier = verifier
        self.trusted_sources = set(trusted_sources)
        self._plugins: dict[str, VerifiedAgentPlugin] = {}

    def load(self, root: Path) -> VerifiedAgentPlugin:
        plugin = load_verified_plugin(root, self.verifier, self.trusted_sources)
        existing = self._plugins.get(plugin.manifest.id)
        if existing is not None and existing.root != plugin.root:
            raise ValueError(f"外部 Agent 插件标识已被占用：{plugin.manifest.id}")
        self._plugins[plugin.manifest.id] = plugin
        return plugin

    def unload(self, plugin_id: str) -> bool:
        return self._plugins.pop(plugin_id, None) is not None

    def plugin(self, plugin_id: str) -> VerifiedAgentPlugin:
        try:
            return self._plugins[plugin_id]
        except KeyError as error:
            raise ValueError(f"外部 Agent 插件未加载：{plugin_id}") from error

    def ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._plugins))

