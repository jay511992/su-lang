from __future__ import annotations

import json
import shutil
from datetime import datetime
from datetime import datetime
from pathlib import Path

from model.ast import Assembly, CodeFile, DataType, ModuleReference, Parameter, Program, SourcePosition, Statement, Subroutine, TypeDefinition, Variable
from storage.paths import ProjectPaths
from project_formats import project_path


class ProjectStore:
    """Persist a Program without coupling storage to the Qt UI."""

    FORMAT = "sulang-project"
    LEGACY_FORMAT = "eide-project"
    VERSION = 2
    MANIFEST_VERSION = 4
    SQLITE_SCHEMA_VERSION = 1

    @staticmethod
    def _backup(target: Path) -> Path | None:
        if not target.exists():
            return None
        backup = target.with_name(f"{target.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(target, backup)
        return backup

    def save_json(self, program: Program, path: str | Path) -> Path:
        target = project_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._backup(target)
        payload = {"format": self.FORMAT, "version": self.VERSION, "program": program.to_dict()}
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)
        return target

    def load_json(self, path: str | Path) -> Program:
        source = Path(path)
        payload = json.loads(source.read_text(encoding="utf-8"))
        if payload.get("format") not in (None, self.FORMAT, self.LEGACY_FORMAT):
            raise ValueError(f"不支持的项目格式：{payload.get('format')}")
        version = int(payload.get("version", 1))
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
        }
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)
        return target

    def load_manifest(self, path: str | Path) -> tuple[Program, bool]:
        """Load metadata and report whether the project uses the new manifest."""
        source = Path(path)
        payload = json.loads(source.read_text(encoding="utf-8"))
        if payload.get("format") not in (None, self.FORMAT, self.LEGACY_FORMAT):
            raise ValueError(f"不支持的项目格式：{payload.get('format')}")
        version = int(payload.get("version", 1))
        if version <= self.VERSION and "program" in payload:
            return Program.from_dict(payload.get("program", payload)), False
        if version > self.MANIFEST_VERSION:
            raise ValueError(f"项目文件版本 {version} 高于当前支持版本 {self.MANIFEST_VERSION}")
        project = payload.get("project", {})
        program = Program(
            id=str(project.get("id") or payload.get("id") or ""),
            name=str(project.get("name", payload.get("name", "未命名项目"))),
            description=str(project.get("description", "")),
            metadata=dict(project.get("metadata", {})),
            module_references=[ModuleReference.from_dict(item) for item in project.get("module_references", [])],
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
                for item in payload.get("assemblies", [])
            ],
            code_files=[CodeFile.from_dict(item) for item in payload.get("code_files", [])],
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

