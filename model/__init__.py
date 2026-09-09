"""Core AST models for the e_ide project."""

from .ast import (
    Assembly,
    CppEmbed,
    CodeFile,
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
from .validator import ModelValidator, ValidationIssue
from .project_templates import (
    PROJECT_METADATA_KEYS, PROJECT_TEMPLATES, ProjectTemplate, create_project,
    template_by_id, validate_project_name,
)

__all__ = [
    "Assembly",
    "CppEmbed",
    "CodeFile",
    "DataType",
    "ModelValidator",
    "ModuleReference",
    "Parameter",
    "Program",
    "SourcePosition",
    "Statement",
    "Subroutine",
    "TypeDefinition",
    "ValidationIssue",
    "Variable",
    "PROJECT_TEMPLATES",
    "PROJECT_METADATA_KEYS",
    "ProjectTemplate",
    "create_project",
    "template_by_id",
    "validate_project_name",
]
