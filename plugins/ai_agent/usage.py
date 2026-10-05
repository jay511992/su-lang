"""Provider 返回的真实使用量元数据；缺失字段保持未知。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class UsageSummary:
    requests: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    cached_tokens: int | None = None
    cost: float | None = None

    @staticmethod
    def from_mapping(value: object) -> UsageSummary:
        if not isinstance(value, Mapping):
            return UsageSummary()

        def integer(*keys: str) -> int | None:
            for key in keys:
                raw = value.get(key)
                if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
                    return raw
            return None

        raw_cost = value.get("cost", value.get("total_cost"))
        cost = float(raw_cost) if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool) else None
        if cost is not None and not isfinite(cost):
            cost = None
        details = value.get("prompt_tokens_details")
        cached = integer("cached_tokens", "cache_read_input_tokens")
        if cached is None and isinstance(details, Mapping):
            raw_cached = details.get("cached_tokens")
            if isinstance(raw_cached, int) and not isinstance(raw_cached, bool) and raw_cached >= 0:
                cached = raw_cached
        raw_requests = value.get("requests", 1)
        requests = raw_requests if isinstance(raw_requests, int) and not isinstance(raw_requests, bool) and raw_requests >= 0 else 1
        return UsageSummary(
            requests=requests,
            prompt_tokens=integer("prompt_tokens", "input_tokens"),
            completion_tokens=integer("completion_tokens", "output_tokens"),
            total_tokens=integer("total_tokens"),
            cached_tokens=cached,
            cost=cost,
        )

    def add(self, other: UsageSummary) -> UsageSummary:
        if self.requests == 0:
            return other
        if other.requests == 0:
            return self

        def total(left: int | None, right: int | None) -> int | None:
            return left + right if left is not None and right is not None else None

        cost = self.cost + other.cost if self.cost is not None and other.cost is not None else None
        return UsageSummary(
            self.requests + other.requests,
            total(self.prompt_tokens, other.prompt_tokens),
            total(self.completion_tokens, other.completion_tokens),
            total(self.total_tokens, other.total_tokens),
            total(self.cached_tokens, other.cached_tokens),
            cost,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "requests": self.requests,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cached_tokens": self.cached_tokens,
            "cost": self.cost,
        }

    @staticmethod
    def label(value: float | None, suffix: str = "") -> str:
        return "未知" if value is None else f"{value}{suffix}"
