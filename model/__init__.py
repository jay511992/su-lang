"""Core AST models for the e_ide project."""

from typing import TYPE_CHECKING

from .ast import (
    Assembly,
    CodeFile,
    Constant,
    CppEmbed,
    DataType,
    ModuleReference,
    Parameter,
    Program,
    SourcePosition,
    Statement,
    Subroutine,
    TypeDefinition,
    Variable,
)
from .component_events import (
    COMPONENT_EVENT_DEFINITIONS,
    ComponentEventDefinition,
    EventParameterDefinition,
    register_event_definition,
    reset_event_definitions,
)
from .flow_ast import (
    FlowAst,
    FlowAstBuilder,
    FlowBreak,
    FlowContinue,
    FlowCountLoop,
    FlowDiagnostic,
    FlowDoWhile,
    FlowEnd,
    FlowForLoop,
    FlowIf,
    FlowInstruction,
    FlowNode,
    FlowReturn,
    FlowSwitch,
    FlowWhile,
    build_flow_ast,
)
from .validator import ModelValidator, ValidationIssue
from .window_form import (
    COMPONENT_DEFINITION_BY_KEY,
    COMPONENT_DEFINITIONS,
    ComponentDefinition,
    ComponentDuiDefinition,
    ComponentDuiEventDefinition,
    ComponentInterfaceDefinition,
    ComponentPreviewDefinition,
    WindowComponent,
    WindowForm,
    component_definition,
    component_definitions,
    component_event_definitions,
    isolated_component_definitions,
    register_component_definition,
    reset_component_definitions,
)

# 服务端只需清单模型，导入时不应创建桌面 IDE 的模板目录。
if TYPE_CHECKING:
    from .project_templates import (
        PROJECT_METADATA_KEYS,
        PROJECT_TEMPLATES,
        ProjectTemplate,
        create_project,
        load_templates,
        template_by_id,
        validate_project_name,
    )


def __getattr__(name: str):
    if name not in {
        "PROJECT_METADATA_KEYS", "PROJECT_TEMPLATES", "ProjectTemplate", "create_project",
        "load_templates", "template_by_id", "validate_project_name",
    }:
        raise AttributeError(name)
    from . import project_templates

    value = getattr(project_templates, name)
    globals()[name] = value
    return value


__all__ = [
    "COMPONENT_DEFINITIONS",
    "COMPONENT_DEFINITION_BY_KEY",
    "COMPONENT_EVENT_DEFINITIONS",
    "PROJECT_METADATA_KEYS",
    "PROJECT_TEMPLATES",
    "Assembly",
    "CodeFile",
    "ComponentDefinition",
    "ComponentDuiDefinition",
    "ComponentDuiEventDefinition",
    "ComponentEventDefinition",
    "ComponentInterfaceDefinition",
    "ComponentPreviewDefinition",
    "Constant",
    "CppEmbed",
    "DataType",
    "EventParameterDefinition",
    "FlowAst",
    "FlowAstBuilder",
    "FlowBreak",
    "FlowContinue",
    "FlowCountLoop",
    "FlowDiagnostic",
    "FlowDoWhile",
    "FlowEnd",
    "FlowForLoop",
    "FlowIf",
    "FlowInstruction",
    "FlowNode",
    "FlowReturn",
    "FlowSwitch",
    "FlowWhile",
    "ModelValidator",
    "ModuleReference",
    "Parameter",
    "Program",
    "ProjectTemplate",
    "SourcePosition",
    "Statement",
    "Subroutine",
    "TypeDefinition",
    "ValidationIssue",
    "Variable",
    "WindowComponent",
    "WindowForm",
    "build_flow_ast",
    "component_definition",
    "component_definitions",
    "component_event_definitions",
    "create_project",
    "isolated_component_definitions",
    "load_templates",
    "register_component_definition",
    "register_event_definition",
    "reset_component_definitions",
    "reset_event_definitions",
    "template_by_id",
    "validate_project_name",
]
