"""断点类型的兼容重导出。

断点数据结构已迁移到 :mod:`model.breakpoints`，使 state/storage 不再反向
依赖 debug 层。本模块保留原有导入路径，兼容既有插件与外部调用方。
"""
from __future__ import annotations

from model.breakpoints import Breakpoint, BreakpointManager

__all__ = ["Breakpoint", "BreakpointManager"]
