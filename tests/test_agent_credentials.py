"""Agent 系统凭据存储与旧版明文设置迁移。"""

import pytest
from PySide6.QtCore import QSettings

from plugins.ai_agent.credentials import CredentialError, MemoryCredentialStore, WindowsCredentialStore
from plugins.ai_agent.provider import ProviderConfig
from plugins.ai_agent.settings import AgentSettings


class FakeWindowsApi:
    def __init__(self):
        self.values: dict[str, bytes] = {}

    def read(self, target: str) -> bytes | None:
        return self.values.get(target)

    def write(self, target: str, value: bytes) -> None:
        self.values[target] = value

    def delete(self, target: str) -> None:
        self.values.pop(target, None)


class FailingCredentialStore:
    def read(self) -> str:
        return ""

    def write(self, secret: str) -> None:
        raise CredentialError("模拟凭据写入失败")

    def delete(self) -> None:
        raise CredentialError("模拟凭据删除失败")


def ini_settings(tmp_path) -> QSettings:
    return QSettings(str(tmp_path / "agent.ini"), QSettings.Format.IniFormat)


def config(key: str) -> ProviderConfig:
    return ProviderConfig("http://localhost:1234/v1", "test", key)


def test_windows_credential_store_encodes_updates_and_deletes_secret():
    api = FakeWindowsApi()
    store = WindowsCredentialStore("SuLang/Test/Credential", api=api)

    assert store.read() == ""
    store.write("私密-key")
    assert api.values[store.target] == "私密-key".encode()
    assert store.read() == "私密-key"
    store.write("updated")
    assert store.read() == "updated"
    store.delete()
    assert store.read() == ""


def test_windows_credential_store_rejects_oversized_and_invalid_values():
    api = FakeWindowsApi()
    store = WindowsCredentialStore("SuLang/Test/Credential", api=api)
    with pytest.raises(CredentialError, match="2560"):
        store.write("x" * 2561)
    api.values[store.target] = b"\xff"
    with pytest.raises(CredentialError, match="编码无效"):
        store.read()


def test_legacy_api_key_migrates_only_after_secure_write(tmp_path):
    raw = ini_settings(tmp_path)
    raw.setValue("api_key", "legacy-secret")
    raw.sync()
    credentials = MemoryCredentialStore()

    loaded = AgentSettings(raw, credential_store=credentials).load()

    assert loaded.api_key == "legacy-secret"
    assert credentials.read() == "legacy-secret"
    assert not raw.contains("api_key")
    assert "legacy-secret" not in (tmp_path / "agent.ini").read_text(encoding="utf-8")


def test_failed_legacy_migration_preserves_original_key(tmp_path):
    raw = ini_settings(tmp_path)
    raw.setValue("api_key", "legacy-secret")
    raw.sync()
    settings = AgentSettings(raw, credential_store=FailingCredentialStore())

    assert settings.load().api_key == "legacy-secret"
    assert raw.value("api_key") == "legacy-secret"
    assert "尚未迁移" in settings.credential_warning


def test_settings_save_uses_credential_store_and_clear_removes_secret(tmp_path):
    raw = ini_settings(tmp_path)
    credentials = MemoryCredentialStore()
    settings = AgentSettings(raw, credential_store=credentials)

    settings.save(config("private-key"))
    assert credentials.read() == "private-key"
    assert not raw.contains("api_key")
    assert "private-key" not in (tmp_path / "agent.ini").read_text(encoding="utf-8")
    restarted = AgentSettings(ini_settings(tmp_path), credential_store=credentials)
    assert restarted.load().api_key == "private-key"

    restarted.save(config(""))
    assert credentials.read() == ""
    assert restarted.load().api_key == ""


def test_failed_credential_save_does_not_replace_existing_settings(tmp_path):
    raw = ini_settings(tmp_path)
    raw.setValue("base_url", "http://old/v1")
    raw.setValue("api_key", "legacy-secret")
    raw.sync()
    settings = AgentSettings(raw, credential_store=FailingCredentialStore())

    with pytest.raises(ValueError, match="模拟凭据写入失败"):
        settings.save(config("new-secret"))

    assert raw.value("base_url") == "http://old/v1"
    assert raw.value("api_key") == "legacy-secret"


def test_environment_key_overrides_store_without_persisting_it(tmp_path, monkeypatch):
    class UnreadableStore(MemoryCredentialStore):
        def read(self) -> str:
            raise AssertionError("环境变量覆盖时不应读取系统凭据")

    credentials = UnreadableStore("stored-secret")
    monkeypatch.setenv("EIDE_AGENT_API_KEY", "environment-secret")
    settings = AgentSettings(ini_settings(tmp_path), credential_store=credentials)

    assert settings.load().api_key == "environment-secret"
    settings.save(config("edited-in-dialog"))
    assert settings.load().api_key == "environment-secret"
    assert credentials.secret == "stored-secret"


def test_environment_override_still_migrates_legacy_plaintext(tmp_path, monkeypatch):
    raw = ini_settings(tmp_path)
    raw.setValue("api_key", "legacy-secret")
    raw.sync()
    credentials = MemoryCredentialStore()
    monkeypatch.setenv("EIDE_AGENT_API_KEY", "environment-secret")

    settings = AgentSettings(raw, credential_store=credentials)

    assert settings.load().api_key == "environment-secret"
    assert credentials.read() == "legacy-secret"
    assert not raw.contains("api_key")


def test_credential_read_is_cached_for_frequent_status_updates(tmp_path):
    class CountingStore(MemoryCredentialStore):
        def __init__(self):
            super().__init__("stored-secret")
            self.read_count = 0

        def read(self) -> str:
            self.read_count += 1
            return super().read()

    credentials = CountingStore()
    settings = AgentSettings(ini_settings(tmp_path), credential_store=credentials)

    assert settings.load().api_key == "stored-secret"
    assert settings.load().api_key == "stored-secret"
    assert credentials.read_count == 1


def test_protocol_persists_and_environment_override_is_locked(tmp_path, monkeypatch):
    raw = ini_settings(tmp_path)
    credentials = MemoryCredentialStore()
    settings = AgentSettings(raw, credential_store=credentials)
    selected = ProviderConfig("https://example.com/v1", "model", "secret", protocol="vendor_native")

    settings.save(selected)

    restarted = AgentSettings(ini_settings(tmp_path), credential_store=credentials)
    assert restarted.load().protocol == "vendor_native"
    monkeypatch.setenv("EIDE_AGENT_PROTOCOL", "chat_completions")
    overridden = AgentSettings(ini_settings(tmp_path), credential_store=credentials)
    assert overridden.protocol_locked
    assert overridden.load().protocol == "chat_completions"
