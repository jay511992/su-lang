"""在临时目录与随机回环端口验证服务，不使用真实反馈或支持库。"""

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from zipfile import ZipFile

import pytest

from services.online_client import Client


class Admin:
    def __init__(self, root, url):
        self.root = root
        self.url = url
        self.opener = build_opener(ProxyHandler({}))

    def call(self, path, fields, data=None):
        headers = {"Authorization": "Basic " + base64.b64encode(b"admin:testing").decode(), "X-SuLang-Admin": "1"}
        if data is None:
            data = json.dumps(fields).encode()
        else:
            headers["X-Release"] = base64.b64encode(json.dumps(fields).encode()).decode()
        try:
            with self.opener.open(Request(self.url + path, data, headers), timeout=10) as response:
                return json.load(response)
        except HTTPError as exc:
            with exc:
                raise ValueError(json.load(exc)["error"]) from exc

    def publish(self, file, kind, **meta):
        return self.call("/publish/" + kind, meta, file.read_bytes())

    def respond(self, ticket, status, reply):
        return self.call("/respond", {"ticket": ticket, "status": status, "reply": reply})


@pytest.fixture(scope="module")
def backend_node():
    node = shutil.which("node")
    compiler = Path("backend/node_modules/typescript/bin/tsc")
    if not node or not compiler.exists():
        pytest.skip("联调需要 Node.js 22.13+ 和 npm --prefix backend ci")
    subprocess.run([node, str(compiler), "-p", "backend"], check=True)
    return node


@pytest.fixture
def service(tmp_path, backend_node):
    env = dict(
        os.environ,
        SULANG_DATA_DIR=str(tmp_path),
        SULANG_API_PORT="0",
        SULANG_ADMIN_PORT="0",
        SULANG_ADMIN_PASSWORD="testing",
    )
    with subprocess.Popen(
        [backend_node, "backend/.build/server.js", "--stop-on-eof"],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf8",
    ) as proc:
        try:
            api = proc.stdout.readline().strip().split()[-1]
            web = proc.stdout.readline().strip().split()[-1]
            yield Admin(tmp_path, web), Client(api)
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)


def sample_rows(items):
    return [item for item in items if item["key"] == "sample"]


def select_sample(dialog):
    index = next(i for i, item in enumerate(dialog.libraries) if item["key"] == "sample")
    dialog.tree.setCurrentItem(dialog.tree.topLevelItem(index))


def library(store, version, **extra):
    path = store.root / "sample.zip"
    manifest = {"id": "sample", "version": version, "name": "示例库", **extra}
    with ZipFile(path, "w") as archive:
        archive.writestr("sample/sample.sulib", json.dumps(manifest))
    return store.publish(path, "library", key="sample", version=version, notes="变更记录")


def test_install_update_and_backup(service, tmp_path):
    store, client = service
    directory = tmp_path / "modules"
    first = library(store, "1.9")
    target = client.install(first, directory)
    (target / "local.txt").write_text("keep")
    latest = library(store, "1.10")
    assert sample_rows(client.catalog()) == [latest]
    assert client.install(latest, directory) == target
    assert next(directory.glob(".backup-*/local.txt")).read_text() == "keep"
    with pytest.raises(ValueError, match="更高版本"):
        client.install(first, directory)
    with pytest.raises(ValueError, match="需要 IDE"):
        client.install(library(store, "2", ide_version=">=9999"), directory)
    with pytest.raises(ValueError, match="支持库 API"):
        client.install(library(store, "3", api_version="9.0"), directory)
    assert json.loads((target / "sample.sulib").read_text())["version"] == "1.10"
    assert sample_rows(client.libraries())[0]["version"] == "1.10"
    assert sample_rows(client.libraries())[0]["latest_version"] == "3"
    with pytest.raises(ValueError, match="高于"):
        library(store, "1.10")


def test_manual_library_and_invalid_package(service, tmp_path):
    store, client = service
    folder = tmp_path / "sample"
    folder.mkdir()
    with pytest.raises(ValueError, match="手动安装"):
        client.install(library(store, "1"), tmp_path)
    assert not list(folder.iterdir())
    with pytest.raises(ValueError, match="不完整"):
        library(store, "2", files=["missing.h"])
    assert len(sample_rows(client.catalog())) == 1


def test_update_download_integrity(service, tmp_path):
    store, client = service
    package = tmp_path / "update.zip"
    with ZipFile(package, "w") as archive:
        archive.writestr("README.md", "sample")
    item = store.publish(package, "ide", version="2.1", notes="测试")
    dest = tmp_path / "saved.zip"
    client.download(next(row for row in client.catalog() if row["kind"] == "ide"), dest)
    assert dest.read_bytes() == package.read_bytes()

    def cancel(percent):
        assert 0 <= percent <= 100
        raise InterruptedError("取消下载")

    dest.write_bytes(b"previous")
    with pytest.raises(InterruptedError):
        Client(client.url, cancel).download(item, dest)
    assert dest.read_bytes() == b"previous"
    (store.root / "packages" / item["sha256"]).write_bytes(b"partial")
    with pytest.raises(ValueError, match="校验失败"):
        client.download(item, dest)
    assert dest.read_bytes() == b"previous"


def test_feedback_persistent_and_private(service):
    store, client = service
    ticket = client.submit("支持库问题", "测试问题", "测试联系")
    assert store.call("/dashboard", {})["tickets"][0]["body"] == "测试问题"
    assert client.status(ticket)["status"] == "待处理"
    store.respond(ticket, "已解决", "已更新")
    result = client.status(ticket)
    assert set(result) == {"status", "updated", "reply"}
    assert result["reply"] == "已更新"
    with pytest.raises(ValueError, match="未找到"):
        client.status("0" * 32)
    with pytest.raises(ValueError):
        client.submit("其他", " ")
    with pytest.raises(ValueError):
        Client("http://example.org")


def test_feedback_dialog(qtbot, service, monkeypatch):
    from PySide6.QtWidgets import QLineEdit, QTabWidget

    from ui.service_center import FeedbackDialog

    store, client = service
    monkeypatch.setenv("SULANG_SERVICE_URL", client.url)
    dialog = FeedbackDialog(None)
    qtbot.addWidget(dialog)
    assert dialog.job is None
    assert not dialog.findChildren(QTabWidget)
    assert set(dialog.findChildren(QLineEdit)) == {dialog.contact, dialog.ticket}
    dialog.body.setPlainText("测试")
    dialog.submit()
    qtbot.waitUntil(lambda: dialog.job is None)
    store.respond(dialog.ticket.text(), "处理中", "已记录")
    dialog.lookup()
    qtbot.waitUntil(lambda: dialog.job is None)
    assert "已记录" in dialog.reply.toPlainText()


def test_invalid_configuration_is_not_displayed(qtbot, monkeypatch):
    from ui.service_center import UpdateDialog

    monkeypatch.setenv("SULANG_SERVICE_URL", "http://invalid.example")
    dialog = UpdateDialog(None)
    qtbot.addWidget(dialog)
    qtbot.waitUntil(lambda: dialog.job is None)
    assert "暂不可用" in dialog.message.text()
    assert "invalid.example" not in dialog.message.text()
    assert not dialog.download_button.isEnabled()


def test_main_window_install_and_update(qtbot, service, tmp_path, monkeypatch):
    from pathlib import Path

    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from ui.main_window import MainWindow
    from ui.service_center import FeedbackDialog, LibraryDialog, UpdateDialog

    store, client = service
    library(store, "1.2")
    update = tmp_path / "update.zip"
    with ZipFile(update, "w") as archive:
        archive.writestr("README.md", "update")
    store.publish(update, "ide", version="999.0", notes="更新说明")
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Yes)
    dest = tmp_path / "download.zip"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(dest), ""))

    monkeypatch.setenv("SULANG_SERVICE_URL", client.url)

    def install(dialog):
        qtbot.waitUntil(lambda: dialog.job is None)
        select_sample(dialog)
        dialog.install_button.click()
        qtbot.waitUntil(lambda: dialog.job is None)
        assert window.module_registry.get("sample").version == "1.2"
        assert not dialog.install_button.isEnabled()

    def update_ide(dialog):
        qtbot.waitUntil(lambda: dialog.job is None)
        assert "更新说明" in dialog.notes.toPlainText()
        dialog.download_button.click()
        qtbot.waitUntil(lambda: dialog.job is None)
        assert dest.read_bytes() == update.read_bytes()

    opened = []
    monkeypatch.setattr(LibraryDialog, "exec", install)
    monkeypatch.setattr(UpdateDialog, "exec", update_ide)
    monkeypatch.setattr(FeedbackDialog, "exec", lambda dialog: opened.append(dialog.windowTitle()))
    monkeypatch.setattr(QMessageBox, "about", lambda parent, title, body: opened.append(title))
    window.library_center_action.trigger()
    window.update_action.trigger()
    window.feedback_action.trigger()
    window.about_action.trigger()
    assert opened == ["意见反馈", "关于"]


def test_version_target_visibility_and_equivalence(service, tmp_path):
    store, client = service
    one = library(store, "1.9")
    two = library(store, "1.10")
    file = store.root / "sample.zip"
    for key, version in [("different", "1.10"), ("sample", "1.11")]:
        with pytest.raises(ValueError, match="不一致"):
            store.publish(file, "library", key=key, version=version)
    with pytest.raises(ValueError, match="高于"):
        library(store, "1.10.0")

    def visibility(active):
        store.call("/visibility", {"key": "sample", "version": "1.10", "active": active})

    visibility(False)
    assert sample_rows(client.catalog()) == [one]
    with pytest.raises(ValueError, match="404"):
        client.install(two, tmp_path / "modules")
    visibility(True)
    assert sample_rows(client.catalog()) == [two]
    with pytest.raises(ValueError, match="兼容性信息"):
        client.install({**two, "ide_version": ">=0.0"}, tmp_path / "modules")


def test_ide_compatible_fallback_and_blocked(qtbot, service, monkeypatch):
    from ui.service_center import LibraryDialog

    store, client = service
    monkeypatch.setenv("SULANG_SERVICE_URL", client.url)
    library(store, "1.9")
    library(store, "1.10", ide_version=">=9999")
    dialog = LibraryDialog(None, {"sample": "1.8"})
    qtbot.addWidget(dialog)
    qtbot.waitUntil(lambda: dialog.job is None)
    select_sample(dialog)
    assert dialog.tree.currentItem().text(2) == "1.9"
    assert dialog.install_button.isEnabled()
    assert "1.10" in dialog.details.toPlainText()
    store.call("/visibility", {"key": "sample", "version": "1.9", "active": False})
    dialog.refresh()
    qtbot.waitUntil(lambda: dialog.job is None)
    select_sample(dialog)
    assert not dialog.install_button.isEnabled()
    assert "需要 IDE" in dialog.details.toPlainText()


def test_builtin_catalog_and_download(service, tmp_path):
    store, client = service
    rows = store.call("/dashboard", {})["libraries"]
    assert rows and all(row["published"] == row["builtin"] for row in rows)
    catalog = {item["key"]: item for item in client.libraries()}
    for row in rows:
        item = catalog[row["key"]]
        assert item["version"] == row["builtin"]
        package = client.download(item, tmp_path / (row["key"] + ".zip"))
        with ZipFile(package) as archive:
            manifest = next(name for name in archive.namelist() if name.endswith(".sulib"))
            data = json.loads(archive.read(manifest))
            assert data["id"] == row["key"]
            assert set(archive.namelist()) == {manifest, *data["files"]}
