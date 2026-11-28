"""兼容入口：流程命令定义已移至 :mod:`model.flow_commands`。

稳定命令 key、显示名称、源码别名和绘制类型属于模型层数据；本模块只保留
原有导入路径，避免调用方和既有测试一次性失效。新代码请直接导入
``model.flow_commands``。
"""

from model.flow_commands import (  # noqa: F401
    DEFAULT_FLOW_COMMANDS,
    FLOW_COMMAND_REGISTRY,
    FlowCommandRegistry,
    FlowCommandSpec,
    FlowPaintType,
    FlowRole,
    canonical_flow_command,
    customize_flow_command,
    default_flow_pair_tails,
    flow_command_aliases,
    flow_command_key,
    flow_command_source_name,
    flow_command_spec,
    flow_command_table_name,
    flow_paint_type,
    flow_pair_head,
    flow_pair_tail,
    flow_pair_tails,
    flow_role,
    is_flow_branch,
    is_flow_only_table_command,
    is_flow_start,
    is_flow_tail,
    register_flow_command,
)
from model.flow_commands import __all__ as _model_all

__all__ = list(_model_all)
