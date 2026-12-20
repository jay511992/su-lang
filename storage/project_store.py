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
from project_formats import is_source_path, project_path
from storage.atomic_file import atomic_write_text
from storage.source_identity import (
    cpp_embed_fingerprint,
    encode_index_value,
    name_fingerprint,
    resource_fingerprint,
    serialized_statement_key,
)


class ProjectStore:
    """Persist a Program without coupling storage to the Qt UI."""

    FORMAT = "sulang-project"
    VERSION = FORMAT_PROJECT_STORE_VERSION
    MANIFEST_VERSION = FORMAT_MANIFEST_VERSION
    SOURCE_FORMAT = "sulang-source-v2"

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

    def load_autosave(self, path: str | Path) -> Program:
        """读取崩溃恢复使用的完整项目快照。"""
        return self.parse_autosave(Path(path).read_text(encoding="utf-8"))

    def parse_autosave(self, text: str) -> Program:
        """解析用于校验版本归属的同一份恢复文本。"""
        try:
            payload = self._object(json.loads(text), "自动保存草稿")
        except json.JSONDecodeError as error:
            raise ValueError(f"自动保存草稿不是有效 JSON：第 {error.lineno} 行") from error
        if payload.get("format") != self.FORMAT or payload.get("version") != self.VERSION:
            raise ValueError("自动保存草稿的格式或版本无效")
        return Program.from_dict(self._object(payload.get("program"), "自动保存草稿 program"))

    def save_manifest(self, program: Program, path: str | Path) -> Path:
        """Save project metadata without making the AST the source of truth."""
        target = project_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._backup(target)
        program.ensure_code_files()
        payload = {
            "format": self.FORMAT,
            "version": self.MANIFEST_VERSION,
            "source_format": self.SOURCE_FORMAT,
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

    def load_manifest(self, path: str | Path) -> Program:
        """载入当前项目清单及源码索引。"""
        return self.parse_manifest(Path(path).read_text(encoding="utf-8"))

    def parse_manifest(self, text: str) -> Program:
        """直接解析已读取的清单，保证保存基线与载入内容一致。"""
        try:
            payload = self._object(json.loads(text), "项目清单")
        except json.JSONDecodeError as error:
            raise ValueError(f"项目清单不是有效 JSON：第 {error.lineno} 行") from error
        if payload.get("format") != self.FORMAT:
            raise ValueError(f"不支持的项目格式：{payload.get('format')}")
        version = payload.get("version")
        if type(version) is not int or version != self.MANIFEST_VERSION:
            raise ValueError(f"不支持的项目清单版本：{version}（当前版本 {self.MANIFEST_VERSION}）")
        if payload.get("source_format") != self.SOURCE_FORMAT:
            raise ValueError(f"不支持的项目源码格式：{payload.get('source_format')}")
        required_sections = [key for key in ("project", "source_index", "code_files", "resource_index") if key not in payload]
        if required_sections:
            raise ValueError(f"项目清单缺少必需区段：{', '.join(required_sections)}")
        project = self._object(payload["project"], "项目清单 project")
        project_metadata = self._object(project.get("metadata", {}), "项目 metadata")
        module_references = self._object_list(project.get("module_references", []), "模块引用")
        assemblies = self._object_list(payload["source_index"], "源码 ID 索引")
        code_files = self._object_list(payload["code_files"], "代码文件")
        for code_file in code_files:
            relative_path = code_file.get("relative_path")
            if not isinstance(relative_path, str) or not is_source_path(relative_path):
                raise ValueError(f"代码文件必须使用 .su 扩展名：{relative_path}")
        forms = self._object_list(payload.get("forms", []), "窗体")
        constants = self._object_list(payload.get("constants", []), "常量")
        resource_index = self._object_list(payload["resource_index"], "资源索引")
        for assembly in assemblies:
            self._validate_manifest_assembly(assembly)
        program = Program(
            id=str(project.get("id") or ""),
            name=str(project.get("name", "未命名项目")),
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
        return program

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
                        {"id": statement.id, "fingerprint": serialized_statement_key(statement.text)}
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
        """读取资源稳定 ID 索引。"""
        fingerprint = str(item.get("fingerprint", ""))
        if not fingerprint:
            raise ValueError("资源索引缺少指纹")
        return ProjectResource(
            id=str(item.get("id") or ""),
            name=encode_index_value(fingerprint),
            resource_id=str(item.get("resource_id", "")),
        )

    @staticmethod
    def _assembly_from_manifest_index(item: dict) -> Assembly:
        """把 ID 索引还原为仅供源码载入匹配的占位 AST。"""
        def placeholder(node: dict) -> str:
            fingerprint = str(node.get("fingerprint", ""))
            if not fingerprint:
                raise ValueError("源码索引缺少指纹")
            return encode_index_value(fingerprint)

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
                            text=placeholder(statement),
                        )
                        for statement in subroutine.get("statements", [])
                    ],
                )
                for subroutine in item.get("subroutines", [])
            ],
        )
