from __future__ import annotations

from dataclasses import replace
import hashlib
from io import BytesIO
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from compiler import toolchain_installer as installer


class Download(BytesIO):
    def __init__(self, content: bytes, url: str = "https://assets.example.test/tool.zip"):
        super().__init__(content)
        self.url = url

    def geturl(self):
        return self.url


def archive_bytes(files: dict[str, bytes]) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def fake_package(name="test", prefix="package", files=None):
    files = files or {"bin/tool.exe": b"program", "lib/dependency.dll": b"complete dependency"}
    content = archive_bytes({f"{prefix}/{name}" if prefix else name: value for name, value in files.items()})
    package = installer.ToolPackage(name, "1.0", f"https://example.test/{name}.zip", len(content),
                                    hashlib.sha256(content).hexdigest(), prefix, ("bin/tool.exe",))
    return package, content


class ToolchainInstallerTests(unittest.TestCase):
    def test_pinned_assets_are_official_https_with_complete_hashes(self):
        self.assertEqual([package.name for package in installer.PACKAGES], ["cmake", "ninja", "mingw64"])
        self.assertEqual(sum(package.size for package in installer.PACKAGES), 328729853)
        for package in installer.PACKAGES:
            self.assertTrue(package.url.startswith("https://github.com/"))
            self.assertRegex(package.sha256, r"^[0-9a-f]{64}$")
            self.assertGreater(package.size, 0)

    def test_installs_full_package_and_skips_verified_repeat_without_network(self):
        package, content = fake_package()
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as directory, patch.object(installer, "PACKAGES", (package,)):
            root = Path(directory)
            messages = []
            with patch.object(installer, "urlopen", return_value=Download(content)) as opened:
                installer.install_toolchain(root, messages.append)
            self.assertEqual(opened.call_args.kwargs["timeout"], 30)
            self.assertEqual((root / "test/bin/tool.exe").read_bytes(), b"program")
            self.assertEqual((root / "test/lib/dependency.dll").read_bytes(), b"complete dependency")
            with patch.object(installer, "urlopen") as opened:
                installer.install_toolchain(root, messages.append)
                opened.assert_not_called()
            self.assertTrue(any("100%" in message for message in messages))
            self.assertTrue(any("跳过下载" in message for message in messages))
            self.assertFalse(any(path.name.startswith(".install-") for path in root.iterdir()))
        self.assertEqual(dict(os.environ), before)

    def test_download_corruption_leaves_existing_files_untouched(self):
        package, content = fake_package()
        with tempfile.TemporaryDirectory() as directory, patch.object(installer, "PACKAGES", (package,)):
            root = Path(directory)
            target = root / package.name
            target.mkdir()
            (target / "existing.txt").write_text("preserve me", encoding="utf-8")
            with patch.object(installer, "urlopen", return_value=Download(content[:-1] + b"x")), self.assertRaisesRegex(ValueError, "完整性"):
                installer.install_toolchain(root)
            self.assertEqual((target / "existing.txt").read_text(encoding="utf-8"), "preserve me")
            self.assertEqual([path.name for path in root.iterdir()], [package.name])

    def test_truncated_and_oversized_downloads_are_rejected(self):
        package, content = fake_package()
        for downloaded in (content[:-1], content + b"x"):
            with self.subTest(size=len(downloaded)), tempfile.TemporaryDirectory() as directory, \
                 patch.object(installer, "PACKAGES", (package,)), \
                 patch.object(installer, "urlopen", return_value=Download(downloaded)), self.assertRaises(ValueError):
                installer.install_toolchain(Path(directory))
            self.assertFalse(Path(directory).exists())

    def test_https_is_required_for_source_and_redirect(self):
        package, content = fake_package()
        for candidate, final_url in ((replace(package, url="http://example.test/tool.zip"), "https://example.test"),
                                     (package, "http://example.test/tool.zip")):
            with self.subTest(source=candidate.url, final=final_url), tempfile.TemporaryDirectory() as directory, \
                 patch.object(installer, "PACKAGES", (candidate,)), \
                 patch.object(installer, "urlopen", return_value=Download(content, final_url)), \
                 self.assertRaisesRegex(ValueError, "HTTPS"):
                installer.install_toolchain(Path(directory))

    def test_zip_escape_paths_and_windows_special_paths_are_rejected(self):
        bad_paths = ("../escape.exe", "/outside.exe", "C:/outside.exe", "folder/../../escape", "folder\\..\\escape",
                     "folder/file:stream", "NUL", "folder/CON.txt", "folder/file. ")
        for name in bad_paths:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                archive = root / "unsafe.zip"
                archive.write_bytes(archive_bytes({name: b"bad"}))
                with self.assertRaises(ValueError):
                    installer._extract(archive, root / "extracted", None)
                self.assertFalse((root / "extracted").exists())

    def test_zip_symlinks_and_case_collisions_are_rejected(self):
        archives = []
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            link = ZipInfo("package/link")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, "../../outside")
        archives.append(output.getvalue())
        archives.append(archive_bytes({"package/A.exe": b"one", "package/a.exe": b"two"}))
        for content in archives:
            with self.subTest(size=len(content)), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                archive = root / "unsafe.zip"
                archive.write_bytes(content)
                with self.assertRaises(ValueError):
                    installer._extract(archive, root / "extracted", None)

    def test_zip_missing_required_binary_does_not_replace_existing_package(self):
        package, content = fake_package(files={"lib/data": b"no executable"})
        with tempfile.TemporaryDirectory() as directory, patch.object(installer, "PACKAGES", (package,)):
            target = Path(directory) / package.name
            target.mkdir()
            (target / "original").write_bytes(b"old content")
            with patch.object(installer, "urlopen", return_value=Download(content)), self.assertRaisesRegex(ValueError, "缺少"):
                installer.install_toolchain(Path(directory))
            self.assertEqual((target / "original").read_bytes(), b"old content")

    def test_tampered_dependency_forces_repair_and_replacement_after_verification(self):
        package, content = fake_package()
        with tempfile.TemporaryDirectory() as directory, patch.object(installer, "PACKAGES", (package,)):
            root = Path(directory)
            with patch.object(installer, "urlopen", return_value=Download(content)):
                installer.install_toolchain(root)
            dependency = root / package.name / "lib/dependency.dll"
            dependency.write_bytes(b"tampered dependency")
            with patch.object(installer, "urlopen", return_value=Download(content)) as opened:
                installer.install_toolchain(root)
                opened.assert_called_once()
            self.assertEqual(dependency.read_bytes(), b"complete dependency")

    def test_atomic_rename_failure_restores_previous_package(self):
        package, content = fake_package()
        with tempfile.TemporaryDirectory() as directory, patch.object(installer, "PACKAGES", (package,)):
            root = Path(directory)
            target = root / package.name
            target.mkdir()
            (target / "old").write_bytes(b"keep")
            rename = Path.rename

            def fail_payload(path, destination):
                if path.name == package.archive_root:
                    raise OSError("simulated rename failure")
                return rename(path, destination)

            with patch.object(installer, "urlopen", return_value=Download(content)), \
                 patch.object(Path, "rename", fail_payload), self.assertRaisesRegex(OSError, "simulated"):
                installer.install_toolchain(root)
            self.assertEqual((target / "old").read_bytes(), b"keep")
            self.assertEqual([path.name for path in root.iterdir()], [package.name])

    def test_rootless_zip_layout_is_installed_without_dropping_files(self):
        package, content = fake_package(prefix="")
        with tempfile.TemporaryDirectory() as directory, patch.object(installer, "PACKAGES", (package,)), \
             patch.object(installer, "urlopen", return_value=Download(content)):
            installer.install_toolchain(Path(directory))
            self.assertTrue((Path(directory) / package.name / "lib/dependency.dll").is_file())

    def test_failed_rollback_still_retains_complete_previous_package(self):
        package, content = fake_package()
        with tempfile.TemporaryDirectory() as directory, patch.object(installer, "PACKAGES", (package,)):
            root = Path(directory)
            target = root / package.name
            target.mkdir()
            (target / "old").write_bytes(b"keep despite rollback failure")
            rename = Path.rename

            def fail_payload_and_rollback(path, destination):
                if path != target:
                    raise OSError("simulated rename failure")
                return rename(path, destination)

            with patch.object(installer, "urlopen", return_value=Download(content)), \
                 patch.object(Path, "rename", fail_payload_and_rollback), self.assertRaisesRegex(OSError, "完整保留"):
                installer.install_toolchain(root)
            backups = list(root.glob(".test-previous-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / "old").read_bytes(), b"keep despite rollback failure")


if __name__ == "__main__":
    unittest.main()
