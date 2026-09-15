"""损坏项目输入的拒绝与错误信息回归测试。"""

import json

import pytest

from model.ast import Assembly, Program, Subroutine
from storage.project_store import ProjectStore


@pytest.mark.parametrize(
    ("value", "message"),
    [([], "项目文件必须是对象"), ({"version": "bad"}, "项目文件 version 必须是整数")],
)
def test_load_json_rejects_malformed_top_level(tmp_path, value, message):
    path = tmp_path / "broken.suproj"
    path.write_text(json.dumps(value), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        ProjectStore().load_json(path)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"version": 4, "project": None}, "项目清单 project必须是对象"),
        ({"version": 4, "project": {"metadata": []}}, "项目 metadata必须是对象"),
        ({"version": 4, "project": {"module_references": "bad"}}, "模块引用必须是对象列表"),
        ({"version": 4, "project": {}, "assemblies": [None]}, "程序集必须是对象列表"),
        (
            {
                "version": 4,
                "project": {},
                "assemblies": [{"subroutines": [{"statements": [{"metadata": []}]}]}],
            },
            "代码语句 metadata必须是对象",
        ),
    ],
)
def test_load_manifest_rejects_malformed_sections(tmp_path, payload, message):
    path = tmp_path / "broken.suproj"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        ProjectStore().load_manifest(path)


def test_program_from_dict_rejects_string_as_statement_list():
    with pytest.raises(ValueError, match="代码语句必须是对象列表"):
        Program.from_dict({"assemblies": [{"subroutines": [{"statements": "oops"}]}]})


@pytest.mark.parametrize("version", [0, -1])
def test_load_manifest_rejects_non_positive_version(tmp_path, version):
    path = tmp_path / "broken.suproj"
    path.write_text(json.dumps({"version": version, "program": {}}), encoding="utf-8")

    with pytest.raises(ValueError, match="必须是正整数"):
        ProjectStore().load_manifest(path)


def test_load_manifest_rejects_incomplete_current_manifest(tmp_path):
    path = tmp_path / "broken.suproj"
    path.write_text(json.dumps({"version": 4, "project": {"name": "损坏项目"}}), encoding="utf-8")

    with pytest.raises(ValueError, match="缺少必需区段.*assemblies.*code_files"):
        ProjectStore().load_manifest(path)


def test_load_manifest_rejects_ambiguous_unwrapped_payload(tmp_path):
    path = tmp_path / "broken.suproj"
    path.write_text(json.dumps({"version": 1, "name": "没有结构"}), encoding="utf-8")

    with pytest.raises(ValueError, match="缺少 program 或完整项目结构"):
        ProjectStore().load_manifest(path)


def test_load_manifest_migrates_unwrapped_legacy_program(tmp_path):
    routine = Subroutine(name="旧子程序")
    program = Program(name="旧版项目", assemblies=[Assembly(name="旧程序集", subroutines=[routine])])
    payload = program.to_dict()
    payload["schema_version"] = 1
    payload["files"] = payload.pop("code_files")
    path = tmp_path / "legacy.eproj"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    restored, is_manifest = ProjectStore().load_manifest(path)

    assert is_manifest is False
    assert restored.name == "旧版项目"
    assert restored.schema_version > payload["schema_version"]
    assert restored.assemblies[0].subroutines[0].id == routine.id
    assert restored.code_files
