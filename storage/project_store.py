from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from model.ast import (
    Assembly,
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
from model.window_form import WindowForm
from project_formats import project_path
from storage.atomic_file import atomic_write_text


class ProjectStore:
    """Persist a Program without coupling storage to the Qt UI."""

    FORMAT = "sulang-project"
    LEGACY_FORMAT = "eide-project"
    VERSION = 2
    MANIFEST_VERSION = 5

    @staticmethod
    def _object(value: object, label: str) -> dict:
        if not isinstance(value, dict):
            raise ValueError(f"{label}必须是对象")  # noqa: TRY004
        return value

    @classmethod
    def _object_list(cls, value: object, label: str) -> list[dict]:
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise ValueError(f"{label}必须是对象列表")
        return value

    @classmethod
    def _validate_manifest_assembly(cls, item: dict) -> None:
        for key, label in (("global_variables", "全局变量"), ("type_definitions", "数据类型"), ("subroutines", "子程序")):
            cls._object_list(item.get(key, []), label)
        for type_definition in cls._object_list(item.get("type_definitions", []), "数据类型"):
            cls._object_list(type_definition.get("members", []), "数据类型成员")
        for subroutine in cls._object_list(item.get("subroutines", []), "子程序"):
            for key, label in (("parameters", "参数"), ("variables", "局部变量"), ("statements", "代码语句")):
                cls._object_list(subroutine.get(key, []), label)
            for statement in cls._object_list(subroutine.get("statements", []), "代码语句"):
                cls._object(statement.get("metadata", {}), "代码语句 metadata")

    @staticmethod
    def _backup(target: Path) -> Path | None:
        if not target.exists():
            return None
        backup = target.with_name(f"{target.name}.bak-{datetime.now().astimezone():%Y%m%d-%H%M%S}")
        shutil.copy2(target, backup)
        return backup

    def save_json(self, program: Program, path: str | Path) -> Path:
        target = project_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._backup(target)
        payload = {"format": self.FORMAT, "version": self.VERSION, "program": program.to_dict()}
        return atomic_write_text(
            target,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )

    def load_json(self, path: str | Path) -> Program:
        source = Path(path)
        try:
            payload = self._object(json.loads(source.read_text(encoding="utf-8")), "项目文件")
        except json.JSONDecodeError as error:
            raise ValueError(f"项目文件不是有效 JSON：第 {error.lineno} 行") from error
        if payload.get("format") not in (None, self.FORMAT, self.LEGACY_FORMAT):
            raise ValueError(f"不支持的项目格式：{payload.get('format')}")
        try:
            version = int(payload.get("version", 1))
        except (TypeError, ValueError) as error:
            raise ValueError("项目文件 version 必须是整数") from error
        if version > self.VERSION:
            raise ValueError(f"项目文件版本 {version} 高于当前支持版本 {self.VERSION}")
        return Program.from_dict(payload.get("program", payload))

    def save_manifest(self, program: Program, path: str | Path) -> Path:
        """Save project metadata without making the AST the source of truth."""
        target = project_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._backup(target)
        program.ensure_code_files()
        payload = {
            "format": self.FORMAT,
            "version": self.MANIFEST_VERSION,
            "source_format": "cpp-source",
            "project": {
                "id": program.id,
                "name": program.name,
                "description": program.description,
                "metadata": dict(program.metadata),
                "module_references": [item.to_dict() for item in program.module_references],
            },
            "assemblies": [self._assembly_manifest_entry(assembly) for assembly in program.assemblies],
            "code_files": [item.to_dict() for item in program.code_files],
            "forms": [item.to_dict() for item in program.forms],
        }
        return atomic_write_text(
            target,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )

    def load_manifest(self, path: str | Path) -> tuple[Program, bool]:
        """Load metadata and report whether the project uses the new manifest."""
        source = Path(path)
        try:
            payload = self._object(json.loads(source.read_text(encoding="utf-8")), "项目清单")
        except json.JSONDecodeError as error:
            raise ValueError(f"项目清单不是有效 JSON：第 {error.lineno} 行") from error
        if payload.get("format") not in (None, self.FORMAT, self.LEGACY_FORMAT):
            raise ValueError(f"不支持的项目格式：{payload.get('format')}")
        try:
            version = int(payload.get("version", 1))
        except (TypeError, ValueError) as error:
            raise ValueError("项目清单 version 必须是整数") from error
        if version < 1:
            raise ValueError("项目清单 version 必须是正整数")
        # 早期恢复副本曾把完整项目错误标记成清单版本 4；只要仍在当前
        # 可识别版本范围且含 program，就按完整项目读取并保持兼容。
        if "program" in payload and version <= self.MANIFEST_VERSION:
            return Program.from_dict(payload.get("program", payload)), False
        if version > self.MANIFEST_VERSION:
            raise ValueError(f"项目文件版本 {version} 高于当前支持版本 {self.MANIFEST_VERSION}")
        # 最早期项目允许直接保存 Program 而没有外层 program 包装。
        # assemblies 是完整项目的必要结构标记，避免普通损坏对象被
        # 静默当作一个空项目迁移。
        if "project" not in payload:
            if "assemblies" not in payload:
                raise ValueError("旧版项目缺少 program 或完整项目结构 assemblies")
            program = Program.from_dict(payload)
            program.ensure_code_files()
            return program, False
        project = self._object(payload.get("project", {}), "项目清单 project")
        project_metadata = self._object(project.get("metadata", {}), "项目 metadata")
        module_references = self._object_list(project.get("module_references", []), "模块引用")
        assemblies = self._object_list(payload.get("assemblies", []), "程序集")
        code_files = self._object_list(payload.get("code_files", []), "代码文件")
        forms = self._object_list(payload.get("forms", []), "窗体")
        for assembly in assemblies:
            self._validate_manifest_assembly(assembly)
        required_sections = [key for key in ("assemblies", "code_files") if key not in payload]
        if required_sections:
            raise ValueError(f"项目清单缺少必需区段：{', '.join(required_sections)}")
        program = Program(
            id=str(project.get("id") or payload.get("id") or ""),
            name=str(project.get("name", payload.get("name", "未命名项目"))),
            description=str(project.get("description", "")),
            metadata=dict(project_metadata),
            module_references=[ModuleReference.from_dict(item) for item in module_references],
            assemblies=[
                Assembly(
                    id=str(item.get("id") or ""),
                    name=str(item.get("name", "程序集1")),
                    remark=str(item.get("remark", "")),
                    global_variables=[
                        Variable(
                            id=str(variable.get("id") or ""),
                            name=str(variable.get("name", "")),
                        )
                        for variable in item.get("global_variables", [])
                    ],
                    type_definitions=[
                        TypeDefinition(
                            id=str(type_definition.get("id") or ""),
                            name=str(type_definition.get("name", "新数据类型")),
                            kind=str(type_definition.get("kind", "struct")),
                            members=[
                                Variable(
                                    id=str(member.get("id") or ""),
                                    name=str(member.get("name", "")),
                                )
                                for member in type_definition.get("members", [])
                            ],
                        )
                        for type_definition in item.get("type_definitions", [])
                    ],
                    subroutines=[
                        Subroutine(
                            id=str(subroutine.get("id") or ""),
                            name=str(subroutine.get("name", "新子程序")),
                            parameters=[
                                Parameter(
                                    id=str(parameter.get("id") or ""),
                                    name=str(parameter.get("name", "")),
                                    type=DataType("通用型"),
                                )
                                for parameter in subroutine.get("parameters", [])
                            ],
                            variables=[
                                Variable(
                                    id=str(variable.get("id") or ""),
                                    name=str(variable.get("name", "")),
                                )
                                for variable in subroutine.get("variables", [])
                            ],
                            statements=[
                                Statement(
                                    id=str(statement.get("id") or ""),
                                    text=str(statement.get("text", "")),
                                    kind=str(statement.get("kind", "raw")),
                                    source_position=SourcePosition.from_dict(statement.get("source_position")),
                                    metadata=dict(statement.get("metadata", {})),
                                )
                                for statement in subroutine.get("statements", [])
                            ],
                        )
                        for subroutine in item.get("subroutines", [])
                    ],
                )
                for item in assemblies
            ],
            code_files=[CodeFile.from_dict(item) for item in code_files],
            forms=[WindowForm.from_dict(item) for item in forms],
        )
        if not program.id:
            program.id = Program().id
        program.ensure_code_files()
        return program, True

    @staticmethod
    def _assembly_manifest_entry(assembly) -> dict:
        return {
            "id": assembly.id,
            "name": assembly.name,
            "remark": assembly.remark,
            "global_variables": [
                {"id": variable.id, "name": variable.name}
                for variable in assembly.global_variables
            ],
            "type_definitions": [
                {
                    "id": type_definition.id,
                    "name": type_definition.name,
                    "kind": type_definition.kind,
                    "members": [
                        {"id": member.id, "name": member.name}
                        for member in type_definition.members
                    ],
                }
                for type_definition in assembly.type_definitions
            ],
            "subroutines": [
                {
                    "id": subroutine.id,
                    "name": subroutine.name,
                    "parameters": [
                        {"id": parameter.id, "name": parameter.name}
                        for parameter in subroutine.parameters
                    ],
                    "variables": [
                        {"id": variable.id, "name": variable.name}
                        for variable in subroutine.variables
                    ],
                    "statements": [
                        {
                            "id": statement.id,
                            "text": statement.text,
                            "kind": statement.kind,
                            "source_position": statement.source_position.to_dict() if statement.source_position else None,
                            "metadata": dict(statement.metadata),
                        }
                        for statement in subroutine.statements
                    ],
                }
                for subroutine in assembly.subroutines
            ],
        }

