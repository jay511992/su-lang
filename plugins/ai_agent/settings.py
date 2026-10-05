"""插件独立配置；API Key 由系统凭据管理器保存。"""

import os
from dataclasses import replace
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread

from PySide6.QtCore import QSettings, QStandardPaths, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from plugins.ai_agent.credentials import CredentialError, CredentialStore, default_credential_store
from plugins.ai_agent.provider import CancelledError, ProviderCapabilityError, ProviderConfig
from plugins.ai_agent.provider_registry import DEFAULT_PROVIDER_REGISTRY, ProviderRegistry
from plugins.ai_agent.theme import SETTINGS_QSS


class AgentSettings:
    def __init__(self, settings: QSettings | None = None, *, credential_store: CredentialStore | None = None):
        self._settings = settings if settings is not None else QSettings("SuLang", "AgentPlugin")
        self._credentials = credential_store or default_credential_store()
        self._environment_key = os.environ.get("EIDE_AGENT_API_KEY", "")
        self._saved_key: str | None = None
        self._credential_warning = ""
        self._override: ProviderConfig | None = None

    @property
    def session_directory(self) -> Path:
        if self._settings.format() == QSettings.Format.IniFormat:
            return Path(self._settings.fileName()).parent / "agent_sessions"
        root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
        return Path(root) / "SuLang" / "AgentPlugin" / "sessions"

    @property
    def skill_directory(self) -> Path:
        if self._settings.format() == QSettings.Format.IniFormat:
            return Path(self._settings.fileName()).parent / "agent_skills"
        root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
        return Path(root) / "SuLang" / "AgentPlugin" / "skills"

    def load(self) -> ProviderConfig:
        if self._override is not None:
            return self._override

        def number(key: str, default: int, minimum: int, maximum: int) -> int:
            try:
                return min(maximum, max(minimum, int(str(self._settings.value(key, default)))))
            except (ValueError, TypeError):
                return default

        if self._environment_key and not self._settings.contains("api_key"):
            api_key = self._environment_key
        else:
            saved_key = self._load_saved_key()
            api_key = self._environment_key or saved_key
        return ProviderConfig(
            base_url=os.environ.get("EIDE_AGENT_BASE_URL", str(self._settings.value("base_url", ""))),
            model=os.environ.get("EIDE_AGENT_MODEL", str(self._settings.value("model", ""))),
            api_key=api_key,
            stream=str(self._settings.value("stream", "true")).lower() == "true",
            timeout=number("timeout", 45, 5, 600),
            max_rounds=number("max_rounds", 16, 1, 64),
            context_limit=number("context_limit", 800_000, 16_000, 2_000_000),
            protocol=os.environ.get("EIDE_AGENT_PROTOCOL", str(self._settings.value("protocol", "chat_completions"))),
        )

    def save(self, config: ProviderConfig) -> None:
        config.validate()
        if not self._environment_key:
            try:
                if config.api_key:
                    self._credentials.write(config.api_key)
                else:
                    self._credentials.delete()
            except CredentialError as error:
                raise ValueError(str(error)) from error
            self._saved_key = config.api_key
            self._remove_legacy_key()
        self._credential_warning = ""
        self._override = replace(config, api_key=self._environment_key or config.api_key)
        for key in ("base_url", "model", "stream", "timeout", "max_rounds", "context_limit", "protocol"):
            self._settings.setValue(key, getattr(config, key))
        self._remember_model(config.model)
        self._settings.sync()

    @property
    def credential_warning(self) -> str:
        return self._credential_warning

    def clear_api_key(self) -> None:
        """删除系统凭据和旧版明文值；环境变量仍由启动环境控制。"""
        try:
            self._credentials.delete()
        except CredentialError as error:
            raise ValueError(str(error)) from error
        self._saved_key = ""
        self._remove_legacy_key()
        if self._override is not None:
            self._override = replace(self._override, api_key=self._environment_key)

    def _load_saved_key(self) -> str:
        if self._saved_key is not None:
            return self._saved_key
        legacy = str(self._settings.value("api_key", "") or "")
        try:
            saved = self._credentials.read()
        except CredentialError as error:
            suffix = "；旧版密钥仍保留在原设置中" if legacy else "；请重新保存 API Key"
            self._credential_warning = str(error) + suffix
            self._saved_key = legacy
            return self._saved_key
        if saved:
            if legacy:
                self._remove_legacy_key()
            self._credential_warning = ""
            self._saved_key = saved
            return self._saved_key
        if not legacy:
            self._credential_warning = ""
            self._saved_key = ""
            return self._saved_key
        try:
            self._credentials.write(legacy)
        except CredentialError as error:
            self._credential_warning = f"旧版 API Key 尚未迁移：{error}；原值未删除"
            self._saved_key = legacy
            return self._saved_key
        self._remove_legacy_key()
        self._credential_warning = ""
        self._saved_key = legacy
        return self._saved_key

    def _remove_legacy_key(self) -> None:
        if self._settings.contains("api_key"):
            self._settings.remove("api_key")
            self._settings.sync()

    def models(self) -> list[str]:
        """返回最近一次模型发现结果，当前模型始终由调用方补入。"""
        value = self._settings.value("models", [])
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, (list, tuple)):
            return []
        result: list[str] = []
        for item in value:
            name = str(item).strip()
            if name and name not in result:
                result.append(name)
        return result[:100]

    def set_models(self, models: list[str]) -> None:
        values: list[str] = []
        for item in models:
            name = str(item).strip()
            if name and name not in values:
                values.append(name)
        self._settings.setValue("models", values[:100])
        self._settings.sync()

    def _remember_model(self, model: str) -> None:
        """把手动填写的模型合入历史列表，避免下拉框刷新后丢失。"""
        value = model.strip()
        if not value:
            return
        values = [value, *(item for item in self.models() if item != value)]
        self._settings.setValue("models", values[:100])

    @property
    def model_locked(self) -> bool:
        """环境模型在当前实例尚未显式保存设置时保持只读。"""
        return bool(os.environ.get("EIDE_AGENT_MODEL", "").strip()) and self._override is None

    @property
    def protocol_locked(self) -> bool:
        return bool(os.environ.get("EIDE_AGENT_PROTOCOL", "").strip()) and self._override is None

    @property
    def approval_mode(self) -> str:
        value = str(self._settings.value("approval_mode", "manual") or "manual")
        return value if value in {"manual", "auto", "full"} else "manual"

    def set_approval_mode(self, mode: str) -> None:
        value = mode if mode in {"manual", "auto", "full"} else "manual"
        self._settings.setValue("approval_mode", value)
        self._settings.sync()

    @property
    def session_retention(self) -> int:
        try:
            return min(100, max(5, int(str(self._settings.value("session_retention", 20)))))
        except (TypeError, ValueError):
            return 20

    def set_session_retention(self, value: int) -> None:
        self._settings.setValue("session_retention", min(100, max(5, int(value))))
        self._settings.sync()

    def set_model(self, model: str) -> bool:
        """切换当前模型而不打开设置对话框。"""
        value = model.strip()
        if not value or self.model_locked:
            return False
        self._settings.setValue("model", value)
        self._remember_model(value)
        self._settings.sync()
        if self._override is not None:
            self._override = replace(self._override, model=value)
        return True


class AgentSettingsDialog(QDialog):
    def __init__(self, settings: AgentSettings, parent=None, *,
                 provider_registry: ProviderRegistry = DEFAULT_PROVIDER_REGISTRY):
        super().__init__(parent)
        self.setWindowTitle("Agent 模型设置")
        self.setMinimumWidth(520)
        self.setStyleSheet(SETTINGS_QSS)
        self.settings = settings
        self.provider_registry = provider_registry
        self.provider_factory = None
        self._provider = None
        self._stop = Event()
        self._queue: Queue = Queue()
        self._request_key: tuple[str, str, str] | None = None
        config = settings.load()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        title = QLabel("Agent 模型设置")
        title.setObjectName("AgentSettingsTitle")
        subtitle = QLabel("配置连接、模型和任务执行策略")
        subtitle.setObjectName("AgentSettingsSubtitle")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        layout.addLayout(heading)
        card = QFrame()
        card.setObjectName("AgentSettingsCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(12, 12, 12, 12)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        self.endpoint = QLineEdit(config.base_url)
        self.endpoint.setPlaceholderText("https://互联网模型服务地址/v1")
        self.protocol = QComboBox()
        for value, label in self.provider_registry.options():
            self.protocol.addItem(label, value)
        if self.protocol.findData(config.protocol) < 0:
            self.protocol.addItem(f"未知协议：{config.protocol}", config.protocol)
        self.protocol.setCurrentIndex(max(0, self.protocol.findData(config.protocol)))
        self.protocol.setEnabled(not settings.protocol_locked)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setEditText(config.model)
        editor = self.model.lineEdit()
        if editor is not None:
            editor.setPlaceholderText("手动填写或获取模型列表，须支持工具调用")
        self.key = QLineEdit(config.api_key)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("API Key 将保存在 Windows 凭据管理器")
        self.stream = QCheckBox("流式显示响应（SSE）")
        self.stream.setChecked(config.stream)
        self.timeout = QSpinBox()
        self.timeout.setRange(5, 600)
        self.timeout.setSuffix(" 秒")
        self.timeout.setValue(int(config.timeout))
        self.rounds = QSpinBox()
        self.rounds.setRange(1, 64)
        self.rounds.setValue(config.max_rounds)
        self.context_limit = QSpinBox()
        self.context_limit.setRange(16_000, 2_000_000)
        self.context_limit.setSingleStep(16_000)
        self.context_limit.setSuffix(" 字符")
        self.context_limit.setValue(config.context_limit)
        self.retention = QSpinBox()
        self.retention.setRange(5, 100)
        self.retention.setSuffix(" 个")
        self.retention.setValue(settings.session_retention)
        form.addRow("接口协议", self.protocol)
        form.addRow("接口地址", self.endpoint)
        form.addRow("模型名称", self.model)
        form.addRow("API Key", self.key)
        form.addRow(self.stream)
        form.addRow("请求超时", self.timeout)
        form.addRow("最大工具轮数", self.rounds)
        form.addRow("上下文上限", self.context_limit)
        form.addRow("会话保留数量", self.retention)
        self.discover_button = QPushButton("连接检查 / 获取模型列表")
        self.discover_button.clicked.connect(self._discover)
        form.addRow(self.discover_button)
        card_layout.addLayout(form)
        layout.addWidget(card)
        note = QLabel("发送任务时，会将任务内容和工具读取的项目源码发送到此服务。\n"
                      "API Key 保存在 Windows 凭据管理器，不写入项目、会话或源码；也可通过 EIDE_AGENT_API_KEY 覆盖。")
        note.setObjectName("AgentSettingsNote")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.error = QLabel()
        self.error.setObjectName("AgentSettingsError")
        self.error.setWordWrap(True)
        if settings.credential_warning:
            self.error.setText(settings.credential_warning)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._poll)
        self.finished.connect(self._cleanup)
        self.protocol.currentIndexChanged.connect(self._update_protocol_controls)
        self._update_protocol_controls()

    def _config(self) -> ProviderConfig:
        return ProviderConfig(
            self.endpoint.text().strip(), self.model.currentText().strip(), self.key.text(),
            self.stream.isChecked(), self.timeout.value(), self.rounds.value(),
            self.context_limit.value(), self.protocol.currentData() or "",
        )

    def _make_provider(self, config: ProviderConfig):
        """测试可注入客户端；正式路径统一由注册表创建。"""
        if self.provider_factory is not None:
            return self.provider_factory(config)
        return self.provider_registry.create(config)

    def _update_protocol_controls(self) -> None:
        try:
            capabilities = self.provider_registry.capabilities(self.protocol.currentData() or "")
        except ValueError as error:
            self.stream.setEnabled(False)
            self.discover_button.setEnabled(False)
            self.error.setText(str(error))
            return
        supports_agent_stream = capabilities.streaming_text and capabilities.streaming_tool_calls
        self.stream.setEnabled(supports_agent_stream)
        self.stream.setToolTip(
            "" if supports_agent_stream else "当前协议不支持流式工具调用，Agent 将使用普通 JSON 响应"
        )
        if not supports_agent_stream:
            self.stream.setChecked(False)
        self.discover_button.setEnabled(capabilities.model_discovery and self._provider is None)
        self.discover_button.setToolTip(
            "" if capabilities.model_discovery else "当前协议不提供模型列表，请手动填写模型名称"
        )

    def _discover(self) -> None:
        try:
            config = self._config()
            config.validate(require_model=False)
            if self.provider_factory is None and not self.provider_registry.capabilities(config.protocol).model_discovery:
                raise ProviderCapabilityError("当前接口协议不支持获取模型列表，请手动填写模型名称")
            provider = self._make_provider(config)
        except (ValueError, ProviderCapabilityError) as error:
            self.error.setText(str(error))
            return
        self._provider = provider
        self._stop = stop = Event()
        queue: Queue = Queue()
        self._queue = queue
        self._request_key = config.protocol, config.base_url, config.api_key
        self.discover_button.setEnabled(False)
        self.error.setText("正在读取模型列表…")
        self._timer.start()

        def run() -> None:
            try:
                queue.put((True, provider.list_models(stop)))
            except CancelledError:
                return
            except (ValueError, OSError) as error:
                message = str(error).replace(config.api_key, "[密钥已隐藏]") if config.api_key else str(error)
                queue.put((False, message))

        Thread(target=run, name="eide-agent-models", daemon=True).start()

    def _poll(self) -> None:
        try:
            success, data = self._queue.get_nowait()
        except Empty:
            return
        self._timer.stop()
        self._provider = None
        self._update_protocol_controls()
        if self._request_key != (self.protocol.currentData(), self.endpoint.text().strip(), self.key.text()):
            self.error.setText("地址或密钥已修改，请重新获取模型列表")
            return
        if success:
            current = self.model.currentText()
            self.model.clear()
            self.model.addItems(data)
            self.settings.set_models(data)
            if current:
                self.model.setEditText(current)
            self.error.setText(f"连接成功，已获取 {len(data)} 个模型。工具调用能力需实际任务验证。")
        else:
            self.error.setText(str(data) + "；服务若不提供模型列表，可手动填写模型名称。")

    def _cleanup(self, *_args) -> None:
        self._stop.set()
        self._timer.stop()
        if self._provider is not None:
            self._provider.cancel()
            self._provider = None

    def _save(self) -> None:
        try:
            config = self._config()
            if self.provider_factory is None:
                self.provider_registry.require_agent(config.protocol)
            self.settings.save(config)
            self.settings.set_session_retention(self.retention.value())
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.accept()
