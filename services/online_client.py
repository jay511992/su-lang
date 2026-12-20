"""IDE 主动发起服务请求，下载验证完成后才替换文件。"""

import hashlib
import json
import os
import re
from collections.abc import Callable
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from services.library_install import install_library
from services.release_versions import CATEGORIES, STATES, checked_text, issues, validate_release, version_key

DEFAULT_URL = "http://127.0.0.1:8765"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    @classmethod
    def configured(cls, progress: Callable[[int], None] | None = None):
        """部署配置只由客户端通信层读取。"""
        try:
            return cls(os.environ.get("SULANG_SERVICE_URL", DEFAULT_URL), progress)
        except ValueError as exc:
            raise ValueError("服务暂不可用，请联系管理员。") from exc

    def __init__(self, url: str, progress: Callable[[int], None] | None = None):
        self.progress = progress
        self.url = url.strip().rstrip("/")
        parts = urlsplit(self.url)
        local = parts.hostname in ("127.0.0.1", "localhost", "::1")
        if (
            not parts.hostname
            or parts.username is not None
            or parts.query
            or parts.fragment
            or parts.port == 0
            or "\\" in self.url
            or re.search(r"[\s\x00-\x1f]", self.url)
            or not (parts.scheme == "https" or local and parts.scheme == "http")
        ):
            raise ValueError("服务配置无效")
        self.opener = build_opener(_NoRedirect(), *([ProxyHandler({})] if local else []))

    def _open(self, path: str, data: dict | None = None):
        request = Request(self.url + "/api/v1/" + path)
        if data is not None:
            request.data = json.dumps(data, ensure_ascii=False).encode()
            request.add_header("Content-Type", "application/json")
        try:
            return self.opener.open(request, timeout=15)
        except HTTPError as exc:
            exc.close()
            if exc.code == 404 and path == "feedback/status":
                raise ValueError("未找到工单，请核对工单号") from exc
            raise ValueError(f"服务请求失败，HTTP {exc.code}") from exc
        except (URLError, TimeoutError, HTTPException) as exc:
            raise ValueError("暂时无法连接，请检查网络或稍后重试。") from exc

    def _json(self, path: str, data: dict | None = None) -> dict:
        with closing(self._open(path, data)) as response:
            raw = response.read((2 << 20) + 1)
        if len(raw) > 2 << 20:
            raise ValueError("服务返回内容过大")
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise TypeError("无效的服务响应")
        return obj

    def catalog(self) -> list[dict]:
        releases = self._json("catalog").get("releases")
        if not isinstance(releases, list):
            raise TypeError("发布目录无效")
        for item in releases:
            validate_release(item)
        return releases

    def libraries(self) -> list[dict]:
        """按版本降序选择最高兼容包，全部不兼容时保留最新版用于显示原因。"""
        releases = self._json("libraries").get("releases")
        if not isinstance(releases, list):
            raise TypeError("支持库目录无效")
        groups: dict[str, list[dict]] = {}
        for item in releases:
            validate_release(item)
            if item["kind"] != "library":
                raise ValueError("支持库类型无效")
            groups.setdefault(item["key"].casefold(), []).append(item)
        result = []
        for rows in groups.values():
            rows.sort(key=lambda row: version_key(row["version"]), reverse=True)
            selected = next((row for row in rows if not issues(row)), rows[0])
            result.append({**selected, "latest_version": rows[0]["version"]})
        return result

    def download(self, item: dict, dest: Path) -> Path:
        validate_release(item)
        digest = hashlib.sha256()
        with NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            with closing(self._open("packages/" + item["sha256"])) as response, temp.open("wb") as output:
                for chunk in iter(lambda: response.read1(256 << 10), b""):
                    if output.tell() + len(chunk) > item["size"]:
                        raise ValueError("下载超出声明大小")
                    digest.update(chunk)
                    output.write(chunk)
                    percent = output.tell() * 100 // item["size"]
                    if self.progress:
                        self.progress(percent)
                if output.tell() != item["size"] or digest.hexdigest() != item["sha256"]:
                    raise ValueError("下载文件长度或 SHA-256 校验失败")
            os.replace(temp, dest)
            return dest
        finally:
            temp.unlink(missing_ok=True)

    def install(self, item: dict, directory: Path) -> Path:
        if item["kind"] != "library":
            raise ValueError("请选择支持库")
        validate_release(item)
        errors = issues(item)
        if errors:
            raise ValueError("，".join(errors))
        with TemporaryDirectory() as folder:
            return install_library(self.download(item, Path(folder) / "library.zip"), item, directory)

    def submit(self, category: str, body: str, contact: str = "") -> str:
        if category not in CATEGORIES:
            raise ValueError("反馈类型无效")
        ticket = self._json(
            "feedback",
            {
                "category": category,
                "body": checked_text(body, 4000),
                "contact": checked_text(contact, 160, optional=True),
            },
        ).get("ticket")
        if not isinstance(ticket, str) or not re.fullmatch("[a-f0-9]{32}", ticket):
            raise ValueError("未收到有效工单号")
        return ticket

    def status(self, ticket: str) -> dict:
        if not re.fullmatch("[a-f0-9]{32}", ticket):
            raise ValueError("请输入完整工单号")
        result = self._json("feedback/status", {"ticket": ticket})
        if result.get("status") not in STATES:
            raise ValueError("工单状态无效")
        checked_text(result.get("reply"), 2000, optional=True)
        return result
