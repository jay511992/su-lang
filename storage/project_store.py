from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from model.ast import (
    Assembly,
    CodeFile,
    Constant,
    DataType,
    ModuleReference,
    Parameter,
    Program,
    Statement,
    Subroutine,
    TypeDefinition,
    Variable,
)
from model.format_versions import MANIFEST_VERSION as FORMAT_MANIFEST_VERSION
from model.format_versions import PROJECT_STORE_VERSION as FORMAT_PROJECT_STORE_VERSION
from model.resources import ProjectResource
from model.window_form import WindowForm
from project_formats import project_path
from storage.atomic_file import atomic_write_text
from storage.source_identity import (
    cpp_embed_fingerprint,
    encode_index_value,
    name_fingerprint,
    resource_fingerprint,
    statement_fingerprint,
)


class ProjectStore:
    """Persist a Program without coupling storage to the Qt UI."""

    FORMAT = "sulang-project"
    LEGACY_FORMAT = "eide-project"
    VERSION = FORMAT_PROJECT_STORE_VERSION
    MANIFEST_VERSION = FORMAT_MANIFEST_VERSION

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
        for key, label in (
            ("global_variables", "全局变量"),
            ("assembly_variables", "程序集变量或类成员"),
            ("type_definitions", "数据类型"),
            ("subroutines", "子程序"),
        ):
            cls._object_list(item.get(key, []), label)
        for type_definition in cls._object_list(item.get("type_definitions", []), "数据类型"):
            cls._object_list(type_definition.get("members", []), "数据类型成员")
        for subroutine in cls._object_list(item.get("subroutines", []), "子程序"):
            for key, label in (("parameters", "参数"), ("variables", "局部变量"), ("statements", "代码语句")):
                cls._object_list(subroutine.get(key, []), label)
            for statement in cls._object_list(subroutine.get("statements", []), "代码语句"):
                if "metadata" in statement:
                    cls._object(statement.get("metadata"), "代码语句 metadata")

    @staticmethod
    def _backup(target: Path) -> Path | None:
        if not target.exists():
            return None
        # 同一秒内连续保存不能覆盖上一份可恢复备份；微秒仍冲突时再追加序号。
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
        backup = target.with_name(f"{target.name}.bak-{stamp}")
        index = 1
        while backup.exists():
            backup = target.with_name(f"{target.name}.bak-{stamp}-{index}")
            index += 1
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
            "source_format": "sulang-source-v2",
            "project": {
                "id": program.id,
                "name": program.name,
                "description": program.description,
                "metadata": dict(program.metadata),
                "module_references": [item.to_dict() for item in program.module_references],
            },
            # 源码节点区只保存稳定 ID 与不可逆指纹，用于从 .su 重建 AST 后
            # 恢复窗体事件、断点等引用；不在项目清单复制任何源码正文。
            "source_index": [self._source_index_entry(assembly) for assembly in program.assemblies],
            "code_files": [self._code_file_manifest_entry(item) for item in program.code_files],
            "forms": [item.to_dict() for item in program.forms],
            "constants": [item.to_dict() for item in program.constants],
            # 资源的名称、类型、路径和备注只保存在资源.su；项目清单仅保留
            # 稳定 ID 与不可逆指纹，供载入源码后恢复界面引用。
            "resource_index": [
                {
                    "id": item.id,
                    "fingerprint": resource_fingerprint(item.name, item.resource_id),
                    "resource_id": item.resource_id,
                }
                for item in program.resources
            ],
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
        source_index_key = "source_index" if "source_index" in payload else "assemblies"
        source_index_label = "源码 ID 索引" if source_index_key == "source_index" else "程序集"
        assemblies = self._object_list(payload.get(source_index_key, []), source_index_label)
        code_files = self._object_list(payload.get("code_files", []), "代码文件")
        forms = self._object_list(payload.get("forms", []), "窗体")
        constants = self._object_list(payload.get("constants", []), "常量")
        resource_index = self._object_list(
            payload.get("resource_index", payload.get("resources", [])),
            "资源索引",
        )
        for assembly in assemblies:
            self._validate_manifest_assembly(assembly)
        required_sections = [
            key for key, present in (
                ("source_index/assemblies", "source_index" in payload or "assemblies" in payload),
                ("code_files", "code_files" in payload),
            )
            if not present
        ]
        if required_sections:
            raise ValueError(f"项目清单缺少必需区段：{', '.join(required_sections)}")
        program = Program(
            id=str(project.get("id") or payload.get("id") or ""),
            name=str(project.get("name", payload.get("name", "未命名项目"))),
            description=str(project.get("description", "")),
            metadata=dict(project_metadata),
            module_references=[ModuleReference.from_dict(item) for item in module_references],
            assemblies=[self._assembly_from_manifest_index(item) for item in assemblies],
            code_files=[CodeFile.from_dict(item) for item in code_files],
            forms=[WindowForm.from_dict(item) for item in forms],
            resources=[self._resource_from_manifest_index(item) for item in resource_index],
            constants=[Constant.from_dict(item) for item in constants],
        )
        if not program.id:
            program.id = Program().id
        program.ensure_code_files()
        return program, True

    @staticmethod
    def _source_index_entry(assembly) -> dict:
        return {
            "id": assembly.id,
            "fingerprint": name_fingerprint(assembly.name),
            "is_class": assembly.is_class,
            "base_class": assembly.base_class,
            "global_variables": [
                {"id": variable.id, "fingerprint": name_fingerprint(variable.name)}
                for variable in assembly.global_variables
            ],
            "assembly_variables": [
                {"id": variable.id, "fingerprint": name_fingerprint(variable.name)}
                for variable in assembly.assembly_variables
            ],
            "type_definitions": [
                {
                    "id": type_definition.id,
                    "fingerprint": name_fingerprint(type_definition.name),
                    "members": [
                        {"id": member.id, "fingerprint": name_fingerprint(member.name)}
                        for member in type_definition.members
                    ],
                }
                for type_definition in assembly.type_definitions
            ],
            "subroutines": [
                {
                    "id": subroutine.id,
                    "fingerprint": name_fingerprint(subroutine.name),
                    "parameters": [
                        {"id": parameter.id, "fingerprint": name_fingerprint(parameter.name)}
                        for parameter in subroutine.parameters
                    ],
                    "variables": [
                        {"id": variable.id, "fingerprint": name_fingerprint(variable.name)}
                        for variable in subroutine.variables
                    ],
                    "statements": [
                        {"id": statement.id, "fingerprint": statement_fingerprint(statement.text)}
                        for statement in subroutine.statements
                    ],
                }
                for subroutine in assembly.subroutines
            ],
        }

    @staticmethod
    def _code_file_manifest_entry(code_file: CodeFile) -> dict:
        """返回不包含内嵌 C++ 正文的代码文件索引。"""
        return {
            "id": code_file.id,
            "name": code_file.name,
            "relative_path": code_file.relative_path,
            "assembly_ids": list(code_file.assembly_ids),
            "file_kind": code_file.file_kind,
            "cpp_embeds": [
                {
                    "id": embed.id,
                    "name": encode_index_value(cpp_embed_fingerprint(embed.mode, embed.name, embed.path)),
                    "mode": embed.mode,
                    "content": "",
                    "path": "",
                    "language": embed.language,
                    "compile_only": embed.compile_only,
                    "enabled": embed.enabled,
                }
                for embed in code_file.cpp_embeds
            ],
        }

    @staticmethod
    def _resource_from_manifest_index(item: dict) -> ProjectResource:
        """读取资源稳定 ID 索引，并兼容旧清单中的完整资源对象。"""
        fingerprint = str(item.get("fingerprint", ""))
        if fingerprint:
            return ProjectResource(
                id=str(item.get("id") or ""),
                name=encode_index_value(fingerprint),
                resource_id=str(item.get("resource_id", "")),
            )
        return ProjectResource.from_dict(item)

    @staticmethod
    def _assembly_from_manifest_index(item: dict) -> Assembly:
        """把 ID 索引还原为仅供源码载入匹配的占位 AST。"""
        def placeholder(node: dict, legacy_key: str = "name") -> str:
            fingerprint = str(node.get("fingerprint", ""))
            return encode_index_value(fingerprint) if fingerprint else str(node.get(legacy_key, ""))

        return Assembly(
            id=str(item.get("id") or ""),
            name=placeholder(item),
            is_class=bool(item.get("is_class", False)),
            global_variables=[
                Variable(id=str(variable.get("id") or ""), name=placeholder(variable))
                for variable in item.get("global_variables", [])
            ],
            assembly_variables=[
                Variable(id=str(variable.get("id") or ""), name=placeholder(variable))
                for variable in item.get("assembly_variables", [])
            ],
            type_definitions=[
                TypeDefinition(
                    id=str(type_definition.get("id") or ""),
                    name=placeholder(type_definition),
                    members=[
                        Variable(id=str(member.get("id") or ""), name=placeholder(member))
                        for member in type_definition.get("members", [])
                    ],
                )
                for type_definition in item.get("type_definitions", [])
            ],
            subroutines=[
                Subroutine(
                    id=str(subroutine.get("id") or ""),
                    name=placeholder(subroutine),
                    parameters=[
                        Parameter(
                            id=str(parameter.get("id") or ""),
                            name=placeholder(parameter),
                            type=DataType("通用型"),
                        )
                        for parameter in subroutine.get("parameters", [])
                    ],
                    variables=[
                        Variable(id=str(variable.get("id") or ""), name=placeholder(variable))
                        for variable in subroutine.get("variables", [])
                    ],
                    statements=[
                        Statement(
                            id=str(statement.get("id") or ""),
                            text=placeholder(statement, "text"),
                        )
                        for statement in subroutine.get("statements", [])
                    ],
                )
                for subroutine in item.get("subroutines", [])
            ],
        )
