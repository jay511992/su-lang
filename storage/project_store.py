from __future__ import annotations

import json
import sqlite3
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

    def save_json(self, program: Program, path: str | Path) -> Path:
        target = project_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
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

    def save_sqlite(self, program: Program, path: str | Path) -> Path:
        program.ensure_code_files()
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(target)
        try:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS project_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS code_files (id TEXT PRIMARY KEY, name TEXT NOT NULL, relative_path TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS module_references (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, path TEXT NOT NULL, enabled INTEGER NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cpp_embeds (id TEXT PRIMARY KEY, code_file_id TEXT NOT NULL REFERENCES code_files(id) ON DELETE CASCADE, name TEXT NOT NULL, mode TEXT NOT NULL, path TEXT NOT NULL, language TEXT NOT NULL, enabled INTEGER NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS code_file_assemblies (code_file_id TEXT NOT NULL REFERENCES code_files(id) ON DELETE CASCADE, assembly_id TEXT NOT NULL REFERENCES assemblies(id) ON DELETE CASCADE, PRIMARY KEY(code_file_id, assembly_id));
                CREATE TABLE IF NOT EXISTS assemblies (id TEXT PRIMARY KEY, name TEXT NOT NULL, remark TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS type_definitions (id TEXT PRIMARY KEY, assembly_id TEXT NOT NULL REFERENCES assemblies(id) ON DELETE CASCADE, name TEXT NOT NULL, kind TEXT NOT NULL, remark TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS global_variables (id TEXT PRIMARY KEY, assembly_id TEXT NOT NULL REFERENCES assemblies(id) ON DELETE CASCADE, name TEXT NOT NULL, data_type TEXT NOT NULL, is_static INTEGER NOT NULL, is_array INTEGER NOT NULL, remark TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS subroutines (id TEXT PRIMARY KEY, assembly_id TEXT NOT NULL REFERENCES assemblies(id) ON DELETE CASCADE, name TEXT NOT NULL, return_type TEXT NOT NULL, remark TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS parameters (id TEXT PRIMARY KEY, subroutine_id TEXT NOT NULL REFERENCES subroutines(id) ON DELETE CASCADE, name TEXT NOT NULL, data_type TEXT NOT NULL, is_by_ref INTEGER NOT NULL, is_nullable INTEGER NOT NULL, is_array INTEGER NOT NULL, remark TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS variables (id TEXT PRIMARY KEY, subroutine_id TEXT NOT NULL REFERENCES subroutines(id) ON DELETE CASCADE, name TEXT NOT NULL, data_type TEXT NOT NULL, is_static INTEGER NOT NULL, is_array INTEGER NOT NULL, remark TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS statements (id TEXT PRIMARY KEY, subroutine_id TEXT NOT NULL REFERENCES subroutines(id) ON DELETE CASCADE, ordinal INTEGER NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idx_subroutines_name ON subroutines(name);
                CREATE INDEX IF NOT EXISTS idx_parameters_name ON parameters(name);
                CREATE INDEX IF NOT EXISTS idx_variables_name ON variables(name);
                """
            )
            for table in ("cpp_embeds", "module_references", "code_file_assemblies", "statements", "variables", "parameters", "subroutines", "global_variables", "type_definitions", "assemblies", "code_files", "project_meta"):
                connection.execute(f"DELETE FROM {table}")
            connection.executemany("INSERT INTO project_meta(key, value) VALUES(?, ?)", [("format", self.FORMAT), ("version", str(self.VERSION)), ("program_id", program.id), ("program_name", program.name)])
            connection.executemany("INSERT INTO code_files(id, name, relative_path) VALUES(?, ?, ?)", [(item.id, item.name, item.relative_path) for item in program.code_files])
            connection.executemany("INSERT INTO module_references(id, name, kind, path, enabled, payload) VALUES(?, ?, ?, ?, ?, ?)", [(item.id, item.name, item.kind, item.path, int(item.enabled), json.dumps(item.to_dict(), ensure_ascii=False)) for item in program.module_references])
            connection.executemany("INSERT INTO cpp_embeds(id, code_file_id, name, mode, path, language, enabled, payload) VALUES(?, ?, ?, ?, ?, ?, ?, ?)", [(embed.id, code_file.id, embed.name, embed.mode, embed.path, embed.language, int(embed.enabled), json.dumps(embed.to_dict(), ensure_ascii=False)) for code_file in program.code_files for embed in code_file.cpp_embeds])
            for assembly in program.assemblies:
                connection.execute("INSERT INTO assemblies(id, name, remark) VALUES(?, ?, ?)", (assembly.id, assembly.name, assembly.remark))
                connection.executemany("INSERT INTO global_variables(id, assembly_id, name, data_type, is_static, is_array, remark) VALUES(?, ?, ?, ?, ?, ?, ?)", [(v.id, assembly.id, v.name, v.type.name, int(v.is_static), int(v.is_array), v.remark) for v in assembly.global_variables])
                connection.executemany("INSERT INTO type_definitions(id, assembly_id, name, kind, remark) VALUES(?, ?, ?, ?, ?)", [(t.id, assembly.id, t.name, t.kind, t.remark) for t in assembly.type_definitions])
                for subroutine in assembly.subroutines:
                    connection.execute("INSERT INTO subroutines(id, assembly_id, name, return_type, remark) VALUES(?, ?, ?, ?, ?)", (subroutine.id, assembly.id, subroutine.name, subroutine.return_type.name, subroutine.remark))
                    connection.executemany("INSERT INTO parameters(id, subroutine_id, name, data_type, is_by_ref, is_nullable, is_array, remark) VALUES(?, ?, ?, ?, ?, ?, ?, ?)", [(p.id, subroutine.id, p.name, p.type.name, int(p.is_by_ref), int(p.is_nullable), int(p.is_array), p.remark) for p in subroutine.parameters])
                    connection.executemany("INSERT INTO variables(id, subroutine_id, name, data_type, is_static, is_array, remark) VALUES(?, ?, ?, ?, ?, ?, ?)", [(v.id, subroutine.id, v.name, v.type.name, int(v.is_static), int(v.is_array), v.remark) for v in subroutine.variables])
                    connection.executemany("INSERT INTO statements(id, subroutine_id, ordinal, kind, text) VALUES(?, ?, ?, ?, ?)", [(s.id, subroutine.id, ordinal, s.kind, s.text) for ordinal, s in enumerate(subroutine.statements)])
            connection.executemany("INSERT INTO code_file_assemblies(code_file_id, assembly_id) VALUES(?, ?)", [(item.id, assembly_id) for item in program.code_files for assembly_id in item.assembly_ids])
            connection.commit()
        except sqlite3.Error as error:
            connection.rollback()
            raise ValueError(f"保存 SQLite 索引失败：{error}") from error
        finally:
            connection.close()
        return target

    def rebuild_index(self, program: Program, project_path: str | Path) -> Path:
        return self.save_sqlite(program, ProjectPaths(project_path).index_file)
