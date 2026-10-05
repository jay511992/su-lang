"""版本化 Agent 技能包、项目锁定、差异预览和回滚。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from difflib import unified_diff
from pathlib import Path

from ide_api import ProjectInstruction

SKILL_LOCK_FILE = "AGENT_SKILLS.json"
MAX_SKILL_BYTES = 256_000


@dataclass(frozen=True)
class SkillManifest:
    id: str
    title: str
    version: str
    source: str
    inputs: dict
    tools: tuple[str, ...]
    output: dict
    digest: str

    @classmethod
    def from_dict(cls, value: dict) -> SkillManifest:
        required = {"id", "title", "version", "source", "inputs", "tools", "output", "digest"}
        if not isinstance(value, dict) or set(value) != required:
            raise ValueError("技能清单字段不完整")
        tools = value["tools"]
        if not isinstance(tools, list) or any(not isinstance(item, str) for item in tools):
            raise ValueError("技能工具依赖无效")
        manifest = cls(
            str(value["id"]), str(value["title"]), str(value["version"]), str(value["source"]),
            value["inputs"], tuple(tools), value["output"], str(value["digest"]),
        )
        manifest.validate()
        return manifest

    def validate(self) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,63}", self.id):
            raise ValueError("技能标识无效")
        if not re.fullmatch(r"0|[1-9]\d*(?:\.\d+){2}(?:[-+][0-9A-Za-z.-]+)?", self.version):
            raise ValueError("技能版本必须为 SemVer")
        if not self.source.strip() or not isinstance(self.inputs, dict) or not isinstance(self.output, dict):
            raise ValueError("技能必须声明来源、输入和输出")
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,95}", item) for item in self.tools):
            raise ValueError("技能工具依赖无效")
        if not re.fullmatch(r"[0-9a-f]{64}", self.digest):
            raise ValueError("技能摘要无效")


@dataclass(frozen=True)
class SkillPackage:
    root: Path
    manifest: SkillManifest
    instructions: str


@dataclass(frozen=True)
class SkillLock:
    id: str
    version: str
    source: str
    digest: str


def _content_digest(manifest: SkillManifest, instructions: str) -> str:
    metadata = asdict(manifest)
    metadata.pop("digest")
    metadata["tools"] = list(manifest.tools)
    raw = json.dumps(metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw + b"\0" + instructions.encode("utf-8")).hexdigest()


def inspect_skill(root: Path, *, trusted_sources: set[str] | None = None) -> SkillPackage:
    root = root.resolve(strict=True)
    manifest_path = root / "skill.json"
    instruction_path = root / "instructions.md"
    if not manifest_path.is_file() or not instruction_path.is_file():
        raise ValueError("技能包必须包含 skill.json 和 instructions.md")
    if manifest_path.resolve().parent != root or instruction_path.resolve().parent != root:
        raise ValueError("技能包文件不能指向目录外部")
    if manifest_path.stat().st_size + instruction_path.stat().st_size > MAX_SKILL_BYTES:
        raise ValueError("技能包超过大小限制")
    manifest = SkillManifest.from_dict(json.loads(manifest_path.read_text(encoding="utf-8")))
    if trusted_sources is not None and manifest.source not in trusted_sources:
        raise ValueError("技能来源未获信任")
    instructions = instruction_path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    if _content_digest(manifest, instructions) != manifest.digest:
        raise ValueError("技能包摘要不匹配")
    return SkillPackage(root, manifest, instructions)


class SkillPackageManager:
    """只管理本机已下载包；该模块没有网络更新入口。"""

    def __init__(self, root: Path | None):
        self.root = root

    def install(self, package_root: Path, trusted_sources: set[str]) -> SkillPackage:
        if self.root is None:
            raise ValueError("当前环境没有可用的技能存储目录")
        package = inspect_skill(package_root, trusted_sources=trusted_sources)
        target = self.root / package.manifest.id / package.manifest.version
        if target.exists():
            installed = inspect_skill(target, trusted_sources=trusted_sources)
            if installed.manifest.digest != package.manifest.digest:
                raise ValueError("同版本技能已存在但内容摘要不同")
            return installed
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".skill-", dir=target.parent))
        try:
            shutil.copy2(package.root / "skill.json", temporary / "skill.json")
            shutil.copy2(package.root / "instructions.md", temporary / "instructions.md")
            os.replace(temporary, target)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
        return inspect_skill(target, trusted_sources=trusted_sources)

    def resolve(self, lock: SkillLock) -> SkillPackage:
        if self.root is None:
            raise ValueError("技能未安装；离线模式不会自动下载")
        target = self.root / lock.id / lock.version
        try:
            package = inspect_skill(target, trusted_sources={lock.source})
        except (OSError, ValueError) as error:
            raise ValueError(f"技能 {lock.id}@{lock.version} 未安装或校验失败；离线模式不会自动下载") from error
        if package.manifest.digest != lock.digest:
            raise ValueError(f"技能 {lock.id}@{lock.version} 与项目锁定摘要不一致")
        return package

    def project_instructions(self, project_file: Path | None) -> tuple[ProjectInstruction, ...]:
        locks = read_skill_locks(project_file)
        return tuple(
            ProjectInstruction(
                f"{SKILL_LOCK_FILE}:{lock.id}@{lock.version}",
                self.resolve(lock).instructions,
            )
            for lock in locks
        )

    @staticmethod
    def preview_upgrade(current: SkillPackage, candidate: SkillPackage) -> str:
        if current.manifest.id != candidate.manifest.id:
            raise ValueError("只能比较同一个技能的不同版本")
        before = json.dumps(asdict(current.manifest), ensure_ascii=False, indent=2, default=list).splitlines()
        after = json.dumps(asdict(candidate.manifest), ensure_ascii=False, indent=2, default=list).splitlines()
        manifest_diff = unified_diff(before, after, fromfile="当前/skill.json", tofile="候选/skill.json", lineterm="")
        instruction_diff = unified_diff(
            current.instructions.splitlines(), candidate.instructions.splitlines(),
            fromfile="当前/instructions.md", tofile="候选/instructions.md", lineterm="",
        )
        return "\n".join((*manifest_diff, "", *instruction_diff))


def read_skill_locks(project_file: Path | None) -> tuple[SkillLock, ...]:
    if project_file is None:
        return ()
    try:
        root = project_file.parent.resolve(strict=True)
        path = root / SKILL_LOCK_FILE
        if not path.is_file() or path.resolve().parent != root or path.stat().st_size > 64_000:
            return ()
        data = json.loads(path.read_text(encoding="utf-8"))
        records = data.get("skills") if isinstance(data, dict) else None
        if not isinstance(records, list) or len(records) > 50:
            raise ValueError("项目技能锁格式无效")
        locks = tuple(SkillLock(**item) for item in records)
        if len({item.id for item in locks}) != len(locks):
            raise ValueError("项目技能锁包含重复技能")
        if any(
            not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,63}", item.id)
            or not re.fullmatch(r"0|[1-9]\d*(?:\.\d+){2}(?:[-+][0-9A-Za-z.-]+)?", item.version)
            or not re.fullmatch(r"[0-9a-f]{64}", item.digest)
            or not item.source
            for item in locks
        ):
            raise ValueError("项目技能锁内容无效")
        return locks
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, KeyError) as error:
        raise ValueError("无法读取项目技能锁") from error


def update_skill_lock(project_file: Path, candidate: SkillPackage) -> None:
    """原子更新项目锁并保留单级备份，供显式回滚。"""
    root = project_file.parent.resolve(strict=True)
    path = root / SKILL_LOCK_FILE
    backup = root / (SKILL_LOCK_FILE + ".bak")
    locks = list(read_skill_locks(project_file)) if path.exists() else []
    if path.exists() and (path.is_symlink() or path.resolve().parent != root):
        raise ValueError("项目技能锁必须位于项目根目录")
    replacement = SkillLock(
        candidate.manifest.id, candidate.manifest.version,
        candidate.manifest.source, candidate.manifest.digest,
    )
    locks = [item for item in locks if item.id != replacement.id]
    locks.append(replacement)
    raw = json.dumps({"version": 1, "skills": [asdict(item) for item in locks]},
                     ensure_ascii=False, indent=2) + "\n"
    if path.exists():
        shutil.copy2(path, backup)
    fd, temporary = tempfile.mkstemp(prefix=".agent-skills-", suffix=".tmp", dir=root)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(raw)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def rollback_skill_lock(project_file: Path) -> bool:
    root = project_file.parent.resolve(strict=True)
    path = root / SKILL_LOCK_FILE
    backup = root / (SKILL_LOCK_FILE + ".bak")
    if not backup.is_file() or backup.resolve().parent != root:
        return False
    os.replace(backup, path)
    return True
