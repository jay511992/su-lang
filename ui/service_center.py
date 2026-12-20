"""独立的支持库、更新和反馈窗口共用异步请求与下载进度。"""

from http.client import HTTPException
from pathlib import Path
from zipfile import BadZipFile

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from modules.compatibility import IDE_VERSION, version_matches
from services.online_client import Client
from services.release_versions import CATEGORIES, issues


class RequestThread(QThread):
    progress = Signal(int)

    def __init__(self, action, parent):
        super().__init__(parent)
        self.last_percent: int = -1
        self.action = action
        self.result = None
        self.error = ""

    def report(self, percent: int):
        if self.isInterruptionRequested():
            raise InterruptedError("已取消下载")
        if self.last_percent != percent:
            self.last_percent = percent
            self.progress.emit(percent)

    def run(self):
        try:
            self.result = self.action(self.report)
        except (
            ValueError,
            TypeError,
            OSError,
            HTTPException,
            BadZipFile,
            KeyError,
            RuntimeError,
            OverflowError,
        ) as exc:
            self.error = str(exc) or "请求失败，请稍后重试"


def _button(text, callback):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


def _row(*widgets):
    row = QHBoxLayout()
    for widget in widgets:
        row.addWidget(widget)
    return row


def _label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class ServiceDialog(QDialog):
    def __init__(self, parent, title: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.job: RequestThread | None = None
        layout = QVBoxLayout(self)
        self.content = QWidget()
        self.page = QVBoxLayout(self.content)
        self.page.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.content)
        self.message = _label()
        self.cancel = _button("取消下载", self._cancel)
        self.cancel.hide()
        layout.addLayout(_row(self.message, self.cancel))

    def reject(self):
        if self.job is None:
            super().reject()
        else:
            self.message.setText("正在处理，请等待操作完成再关闭。")

    def _cancel(self):
        if self.job:
            self.job.requestInterruption()
            self.cancel.setEnabled(False)
            self.message.setText("正在取消下载…")

    def _progress(self, percent):
        if self.job and not self.job.isInterruptionRequested():
            self.message.setText(f"正在下载 {percent}%" if percent < 100 else "正在校验并保存…")
            self.cancel.setEnabled(percent < 100)

    def _request(self, operation, done, *, downloading=False):
        if self.job is not None:
            return
        self.job = RequestThread(lambda report: operation(Client.configured(report)), self)
        self.job.progress.connect(self._progress)
        self.cancel.setVisible(downloading)
        self.cancel.setEnabled(True)
        self.done_callback = done
        self.job.finished.connect(self._finished)
        self.message.setText("正在处理，请稍候…")
        self.content.setEnabled(False)
        self.job.start()

    def _finished(self):
        job, self.job = self.job, None
        self.cancel.hide()
        self.content.setEnabled(True)
        assert job is not None
        job.deleteLater()
        self.message.setText(job.error)
        if not job.error:
            self.done_callback(job.result)


class LibraryDialog(ServiceDialog):
    installed = Signal()

    def __init__(self, parent, versions: dict[str, str]):
        super().__init__(parent, "支持库中心")
        self.resize(760, 460)
        self.versions = versions
        self.libraries: list[dict] = []
        page = self.page
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["支持库", "本机版本", "可用版本", "大小", "状态"])
        self.tree.setColumnWidth(0, 260)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(100)
        self.install_button = _button("安装", self._install)
        self.install_button.setEnabled(False)
        self.tree.currentItemChanged.connect(self._selection)
        page.addWidget(self.tree)
        page.addWidget(self.details)
        page.addLayout(_row(_button("刷新目录", self.refresh), self.install_button))

        self.refresh()

    def refresh(self):
        self._request(lambda client: client.libraries(), self._catalog)

    def _catalog(self, items):
        self.tree.clear()
        self.libraries = [i for i in items if i["kind"] == "library"]
        for item in self.libraries:
            local = self.versions.get(item["key"], "—")
            row = QTreeWidgetItem([item["name"], local, item["version"], f"{item['size'] / 1024:.1f} KB"])
            status, _enabled = self._status(item)
            row.setText(4, status)
            row.setToolTip(0, item["key"])
            self.tree.addTopLevelItem(row)
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.message.setText(f"已获取 {len(self.libraries)} 个支持库")

    def _status(self, item):
        if issues(item):
            return "不兼容", False
        local = self.versions.get(item["key"])
        if not local:
            return "可安装", True
        try:
            if version_matches(item["version"], ">" + local):
                return "可更新", True
            return ("已安装" if version_matches(item["version"], "==" + local) else "本机版本更高"), False
        except ValueError:
            return "本机版本异常", False

    def _selected(self):
        index = self.tree.indexOfTopLevelItem(self.tree.currentItem())
        return self.libraries[index] if 0 <= index < len(self.libraries) else None

    def _selection(self):
        item = self._selected()
        self.install_button.setEnabled(False)
        self.details.clear()
        if item:
            status, enabled = self._status(item)
            lines = [f"{item['key']}   ·   IDE {item['ide_version'] or '不限'}   ·   API {item['api_version']}"]
            if item["latest_version"] != item["version"]:
                lines.append(f"最新版 {item['latest_version']} 不兼容，已选择最高兼容版本 {item['version']}")
            lines.extend(issues(item))
            lines.append(item["notes"])
            self.details.setPlainText("\n".join(lines))
            self.install_button.setText(("更新" if self.versions.get(item["key"]) else "安装") if enabled else status)
            self.install_button.setEnabled(enabled)

    def _install(self):
        item = self._selected()
        if not item:
            return
        directory = Path.home() / ".sulang" / "modules"
        text = (
            f"安装 {item['key']} {item['version']} 到用户支持库目录？\n"
            "支持库可能包含本机代码，并影响引用同名库的项目。请确认来源可信。"
        )
        box = QMessageBox(QMessageBox.Icon.Question, "确认安装", "", parent=self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() == QMessageBox.StandardButton.Yes:
            self._request(lambda client: client.install(item, directory), self._installed, downloading=True)

    def _installed(self, path):
        self.installed.emit()
        self._catalog(self.libraries)
        self.message.setText(f"已安装到 {path}。项目内同名支持库优先，新引用需手动添加。")


class UpdateDialog(ServiceDialog):
    def __init__(self, parent):
        super().__init__(parent, "检查更新")
        self.resize(520, 320)
        self.release: dict | None = None
        page = self.page
        page.addWidget(_label(f"当前版本   SuLang IDE {IDE_VERSION}"))
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        page.addWidget(self.notes)
        page.addWidget(_label("下载后请退出 IDE，手动解压到新目录。当前安装不会被替换。"))
        self.download_button = _button("保存更新包…", self._download)
        self.download_button.setEnabled(False)
        page.addLayout(_row(_button("重新检查", self.refresh), self.download_button))

        self.refresh()

    def refresh(self):
        self.download_button.setEnabled(False)
        self.notes.clear()
        self._request(lambda client: client.catalog(), self._catalog)
        self.message.setText("正在检查更新…")

    def _catalog(self, items):
        self.release = next((i for i in items if i["kind"] == "ide"), None)
        update = self.release and version_matches(self.release["version"], ">" + IDE_VERSION)
        self.download_button.setEnabled(bool(update))
        if self.release:
            r = self.release
            title = "发现新版本" if update else "当前已是最新版本"
            self.notes.setPlainText(
                f"{title}   {r['version']}   {r['size'] / 1048576:.2f} MB\n\n{r['notes']}\n\nSHA-256  {r['sha256']}"
            )
        else:
            self.notes.setPlainText("暂无可用更新。")
        self.message.setText("检查完成")

    def _download(self):
        item = self.release
        if not item:
            return
        name, _ = QFileDialog.getSaveFileName(self, "保存更新包", f"SuLang-{item['version']}.zip", "ZIP (*.zip)")
        if name:
            self._request(
                lambda client: client.download(item, Path(name)),
                lambda path: self.message.setText(f"已校验并保存到 {path}"),
                downloading=True,
            )


class FeedbackDialog(ServiceDialog):
    def __init__(self, parent):
        super().__init__(parent, "意见反馈")
        self.resize(560, 430)
        page = self.page
        self.category = QComboBox()
        self.category.addItems(CATEGORIES)
        self.contact = QLineEdit()
        self.contact.setPlaceholderText("联系方式（选填）")
        self.contact.setMaxLength(160)
        page.addLayout(_row(self.category, self.contact))
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText("请描述问题、复现步骤或改进建议，最多 4000 字。请勿填写密码等敏感信息。")
        page.addWidget(self.body)
        page.addWidget(_label("仅发送以上填写的内容。请保存工单号，凭号可查看回复。"))
        page.addWidget(_button("提交反馈", self.submit))
        self.ticket = QLineEdit()
        self.ticket.setPlaceholderText("工单号")
        page.addLayout(_row(self.ticket, _button("查询进度", self.lookup)))
        self.reply = QPlainTextEdit()
        self.reply.setReadOnly(True)
        self.reply.setMaximumHeight(95)
        self.ticket.textChanged.connect(self.reply.clear)
        page.addWidget(self.reply)

    def submit(self):
        fields = self.category.currentText(), self.body.toPlainText(), self.contact.text()
        self._request(lambda client: client.submit(*fields), self._submitted)

    def _submitted(self, ticket):
        self.body.clear()
        self.contact.clear()
        self.ticket.setText(ticket)
        self.ticket.selectAll()
        self.message.setText("已提交，请复制并妥善保存工单号。")

    def lookup(self):
        ticket = self.ticket.text().strip()
        self._request(
            lambda client: client.status(ticket),
            lambda result: self.reply.setPlainText(result["status"] + "\n" + result["reply"]),
        )
