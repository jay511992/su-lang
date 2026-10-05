"""MCP/外部工具注册、逐类授权、限额调用和脱敏审计。"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from threading import Lock
from time import monotonic
from typing import Protocol


class ToolCapability(str, Enum):
    SOURCE_READ = "source_read"
    SOURCE_WRITE = "source_write"
    FILE_READ = "file_read"
    FILE_WRITE = "file_write"
    NETWORK = "network"
    PROCESS = "process"


class ApprovalPolicy(str, Enum):
    DENY = "deny"
    ASK = "ask"
    ALLOW = "allow"


@dataclass(frozen=True)
class ExternalToolSpec:
    name: str
    description: str
    input_schema: dict
    capabilities: tuple[ToolCapability, ...] = ()


@dataclass(frozen=True)
class ExternalServerSpec:
    id: str
    title: str
    source: str
    tools: tuple[ExternalToolSpec, ...]
    timeout: float = 30.0
    output_limit: int = 64_000

    def validate(self) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,63}", self.id):
            raise ValueError("外部工具服务器标识无效")
        if not self.source.strip():
            raise ValueError("外部工具服务器必须声明来源")
        if not 1 <= self.timeout <= 300 or not 1024 <= self.output_limit <= 1_000_000:
            raise ValueError("外部工具超时或输出上限无效")
        names: set[str] = set()
        for tool in self.tools:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", tool.name) or tool.name in names:
                raise ValueError("外部工具名称无效或重复")
            if not isinstance(tool.input_schema, dict):
                raise TypeError("外部工具输入结构无效")
            names.add(tool.name)


@dataclass(frozen=True)
class ExternalToolResult:
    output: object
    truncated: bool = False


@dataclass(frozen=True)
class ToolAuditRecord:
    server_id: str
    tool_name: str
    capabilities: tuple[str, ...]
    state: str
    elapsed_ms: int


class ExternalToolInvoker(Protocol):
    def invoke(self, tool_name: str, arguments: dict, timeout: float,
               output_limit: int) -> ExternalToolResult: ...


class ExternalAuthorization:
    """授权键精确到服务器、工具和能力；未设置时一律拒绝。"""

    def __init__(self) -> None:
        self._policies: dict[tuple[str, str, ToolCapability], ApprovalPolicy] = {}

    def set_policy(self, server_id: str, tool_name: str, capability: ToolCapability,
                   policy: ApprovalPolicy) -> None:
        self._policies[(server_id, tool_name, capability)] = policy

    def policy(self, server_id: str, tool_name: str,
               capability: ToolCapability) -> ApprovalPolicy:
        return self._policies.get((server_id, tool_name, capability), ApprovalPolicy.DENY)


@dataclass
class ExternalToolRegistry:
    authorization: ExternalAuthorization = field(default_factory=ExternalAuthorization)
    approval: Callable[[ExternalServerSpec, ExternalToolSpec, ToolCapability], bool] | None = None
    _servers: dict[str, tuple[ExternalServerSpec, ExternalToolInvoker]] = field(default_factory=dict)
    _audit: list[ToolAuditRecord] = field(default_factory=list)
    _lock: Lock = field(default_factory=Lock)

    def register(self, server: ExternalServerSpec, invoker: ExternalToolInvoker) -> None:
        server.validate()
        if server.id in self._servers:
            raise ValueError(f"外部工具服务器已注册：{server.id}")
        self._servers[server.id] = server, invoker

    def definitions(self) -> list[dict]:
        definitions = []
        for server, _invoker in self._servers.values():
            for tool in server.tools:
                if any(self.authorization.policy(server.id, tool.name, capability) == ApprovalPolicy.DENY
                       for capability in tool.capabilities):
                    continue
                definitions.append({
                    "type": "function",
                    "function": {
                        "name": f"external__{server.id}__{tool.name}",
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    },
                })
        return definitions

    def invoke(self, exposed_name: str, arguments: dict) -> ExternalToolResult:
        server, tool, invoker = self._resolve(exposed_name)
        for capability in tool.capabilities:
            policy = self.authorization.policy(server.id, tool.name, capability)
            if policy == ApprovalPolicy.DENY:
                raise PermissionError(f"外部工具未获 {capability.value} 权限")
            if policy == ApprovalPolicy.ASK and (
                self.approval is None or not self.approval(server, tool, capability)
            ):
                raise PermissionError(f"用户未批准外部工具的 {capability.value} 权限")
        started = monotonic()
        state = "error"
        try:
            result = invoker.invoke(tool.name, arguments, server.timeout, server.output_limit)
            raw = json.dumps(result.output, ensure_ascii=False, default=str).encode("utf-8")
            if len(raw) > server.output_limit:
                output = raw[:server.output_limit].decode("utf-8", errors="ignore")
                result = ExternalToolResult(output, True)
            state = "done"
            return result
        finally:
            record = ToolAuditRecord(
                server.id,
                tool.name,
                tuple(item.value for item in tool.capabilities),
                state,
                int((monotonic() - started) * 1000),
            )
            with self._lock:
                self._audit.append(record)
                self._audit[:] = self._audit[-1000:]

    def audit(self) -> tuple[ToolAuditRecord, ...]:
        with self._lock:
            return tuple(self._audit)

    def _resolve(self, exposed_name: str) -> tuple[ExternalServerSpec, ExternalToolSpec, ExternalToolInvoker]:
        match = re.fullmatch(r"external__([a-z0-9_.-]+)__([A-Za-z_][A-Za-z0-9_.-]*)", exposed_name)
        if match is None or match.group(1) not in self._servers:
            raise ValueError(f"外部工具未注册：{exposed_name}")
        server, invoker = self._servers[match.group(1)]
        tool = next((item for item in server.tools if item.name == match.group(2)), None)
        if tool is None:
            raise ValueError(f"外部工具未注册：{exposed_name}")
        return server, tool, invoker


class McpStdioInvoker:
    """每次调用启动独立 MCP stdio 进程，超时后直接终止。"""

    def __init__(self, command: tuple[str, ...], *, environment: dict[str, str] | None = None):
        if not command:
            raise ValueError("MCP 命令不能为空")
        self.command = command
        self.environment = dict(environment or {})

    def invoke(self, tool_name: str, arguments: dict, timeout: float,
               output_limit: int) -> ExternalToolResult:
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {
                    "name": "sulang-ide", "version": "1",
                },
            }},
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": tool_name, "arguments": arguments,
            }},
        ]
        payload = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in requests)
        environment = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")
                       if key in os.environ}
        environment.update(self.environment)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=environment,
            creationflags=flags,
        )
        try:
            stdout, _stderr = process.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()
            raise TimeoutError("MCP 工具调用超时") from error
        raw = stdout.encode("utf-8")
        truncated = len(raw) > output_limit
        if truncated:
            raw = raw[:output_limit]
            stdout = raw.decode("utf-8", errors="ignore")
        responses = []
        for line in stdout.splitlines():
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                responses.append(value)
        response = next((item for item in responses if item.get("id") == 2), None)
        if response is None:
            raise ValueError("MCP 工具未返回有效响应")
        if response.get("error"):
            raise ValueError("MCP 工具调用失败")
        return ExternalToolResult(response.get("result"), truncated)
