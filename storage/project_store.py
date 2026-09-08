from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from model.ast import Program
from storage.paths import ProjectPaths


class ProjectStore:
    """Persist a Program without coupling storage to the Qt UI."""

    FORMAT = "eide-project"
    VERSION = 2

    def save_json(self, program: Program, path: str | Path) -> Path:
        target = Path(path).with_suffix(".eproj")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {"format": self.FORMAT, "version": self.VERSION, "program": program.to_dict()}
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(target)
        return target

    def load_json(self, path: str | Path) -> Program:
        source = Path(path)
        payload = json.loads(source.read_text(encoding="utf-8"))
        if payload.get("format") not in (None, self.FORMAT):
            raise ValueError(f"不支持的项目格式：{payload.get('format')}")
        version = int(payload.get("version", 1))
        if version > self.VERSION:
            raise ValueError(f"项目文件版本 {version} 高于当前支持版本 {self.VERSION}")
        return Program.from_dict(payload.get("program", payload))

    def save_sqlite(self, program: Program, path: str | Path) -> Path:
        program.ensure_code_files()
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(target) as connection:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS project_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS code_files (id TEXT PRIMARY KEY, name TEXT NOT NULL, relative_path TEXT NOT NULL);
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
            for table in ("code_file_assemblies", "statements", "variables", "parameters", "subroutines", "global_variables", "type_definitions", "assemblies", "code_files", "project_meta"):
                connection.execute(f"DELETE FROM {table}")
            connection.executemany("INSERT INTO project_meta(key, value) VALUES(?, ?)", [("format", self.FORMAT), ("version", str(self.VERSION)), ("program_id", program.id), ("program_name", program.name)])
            connection.executemany("INSERT INTO code_files(id, name, relative_path) VALUES(?, ?, ?)", [(item.id, item.name, item.relative_path) for item in program.code_files])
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
        connection.close()
        return target

    def rebuild_index(self, program: Program, project_path: str | Path) -> Path:
        return self.save_sqlite(program, ProjectPaths(project_path).index_file)
