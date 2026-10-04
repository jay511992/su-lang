"""运行 AI Agent 真实服务兼容性探测并保存脱敏报告。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

# 允许从 tools 目录直接运行，不要求先安装项目。
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from plugins.ai_agent.compatibility import CompatibilityTarget, build_compatibility_report
from plugins.ai_agent.provider import ProviderConfig
from plugins.ai_agent.settings import AgentSettings

DEFAULT_FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "agent_protocol_compatibility.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "docs" / "agent_compatibility_results.json"


def _environment_target() -> CompatibilityTarget:
    prefix = "EIDE_AGENT_COMPAT_REMOTE"
    url = os.environ.get(f"{prefix}_URL", "").strip()
    model = os.environ.get(f"{prefix}_MODEL", "").strip()
    service = os.environ.get(f"{prefix}_SERVICE", "").strip() or "configured-remote"
    if not url and not model:
        return CompatibilityTarget(service, None)
    if not url or not model:
        raise ValueError(f"{prefix}_URL 和 {prefix}_MODEL 必须同时设置")
    return CompatibilityTarget(service, ProviderConfig(
        url,
        model,
        os.environ.get(f"{prefix}_KEY", ""),
        timeout=45,
    ))


def _service_label(base_url: str) -> str:
    """只识别已知厂商名，未知主机不会写入报告。"""
    hostname = (urlsplit(base_url).hostname or "").lower()
    known = {
        "api.deepseek.com": "DeepSeek",
        "api.openai.com": "OpenAI",
        "api.anthropic.com": "Anthropic compatibility endpoint",
    }
    return known.get(hostname, "configured-remote")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="探测 AI Agent Chat Completions 兼容性并输出脱敏 JSON")
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE, help="协议夹具路径")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="脱敏报告输出路径")
    parser.add_argument(
        "--use-agent-settings",
        action="store_true",
        help="互联网 API 专用环境变量未设置时，使用当前 Agent 设置和 Windows 凭据",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    remote = _environment_target()
    if remote.config is None and args.use_agent_settings:
        config = AgentSettings().load()
        if config.base_url.strip() and config.model.strip():
            remote = CompatibilityTarget(_service_label(config.base_url), config)
    report = build_compatibility_report([remote], fixture=fixture)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    statuses = ", ".join(f"{target['service']}={target['status']}" for target in report["targets"])
    print(f"兼容性报告已保存：{args.output.resolve()}")
    print(f"目标状态：{statuses}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
