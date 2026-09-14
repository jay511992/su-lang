"""损坏项目输入的拒绝与错误信息回归测试。"""

import json

import pytest

from model.ast import Program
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
