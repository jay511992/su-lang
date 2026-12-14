"""编译器本地化输出的编码回归。"""

import os
import subprocess
import sys

import pytest

from compiler.process_executor import ProcessExecutor, decode_process_output

MESSAGE = "错误 C2065: 未定义的标识符"


def test_decode_process_output_keeps_utf8():
    assert decode_process_output(MESSAGE.encode("utf-8")) == MESSAGE


def test_decode_process_output_falls_back_to_windows_code_page():
    assert decode_process_output(MESSAGE.encode("cp936")) == MESSAGE


def test_decode_process_output_accepts_text_and_none():
    assert decode_process_output(MESSAGE) == MESSAGE
    assert decode_process_output(None) == ""


def test_executor_decodes_localized_compiler_output(tmp_path):
    code = (
        "import sys\n"
        f"sys.stdout.buffer.write({MESSAGE!r}.encode('cp936'))\n"
        "sys.stdout.buffer.flush()\n"
    )
    completed = ProcessExecutor().run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env=dict(os.environ),
        timeout=5,
    )
    assert completed.returncode == 0
    assert completed.stdout.strip() == MESSAGE


def test_timeout_output_is_decoded_before_exception(tmp_path):
    code = (
        "import sys, time\n"
        f"sys.stdout.buffer.write({MESSAGE!r}.encode('cp936'))\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(20)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired) as error:
        ProcessExecutor().run(
            [sys.executable, "-c", code],
            cwd=tmp_path,
            env=dict(os.environ),
            timeout=0.5,
        )
    assert error.value.output == MESSAGE
