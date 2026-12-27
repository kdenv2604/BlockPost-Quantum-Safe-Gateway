"""Проверки сохранности и отката установщика на изолированном системном дереве.

Запуск: sudo python3 -I -B checks/gateway-quickstart/test-riscv64-installer.py
Фиктивные host/SDK и версии проверяют ветвление, а не исполнение .NET.
"""

import hashlib
import importlib.util
import io
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("runtime_installer", Path(__file__).resolve().parents[2]
                                              / "tools/install-riscv64-dotnet.py")
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)
ELF = b"\x7fELF\x02\x01\x01" + bytes(11) + b"\xf3\x00"


def write(path, data=b"original", mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def snapshot(root):
    return {str(path.relative_to(root)): (path.readlink().as_posix() if path.is_symlink() else path.read_bytes())
            for path in root.rglob("*") if path.is_symlink() or path.is_file()}


class InstallerChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="blockpost-installer-check-")
        self.addCleanup(self.temporary.cleanup)
        self.prefix = Path(self.temporary.name) / "system"
        for directory in ("usr/share", "usr/bin", "etc"):
            (self.prefix / directory).mkdir(parents=True, exist_ok=True)
        self.root = self.prefix / "usr/share/dotnet"
        self.archive = Path(self.temporary.name) / "runtime.tar.gz"
        files = {"dotnet": ELF, "LICENSE.txt": b"license", "ThirdPartyNotices.txt": b"notices",
                 "host/fxr/10.0.16/libhostfxr.so": b"fxr16",
                 "shared/Microsoft.NETCore.App/10.0.16/System.Private.CoreLib.dll": b"core16",
                 "shared/Microsoft.AspNetCore.App/10.0.16/Microsoft.AspNetCore.dll": b"asp16"}
        with tarfile.open(self.archive, "w:gz") as package:
            for name, data in files.items():
                entry = tarfile.TarInfo("./" + name)
                entry.size = len(data)
                entry.mode = 0o755 if name == "dotnet" else 0o644
                package.addfile(entry, io.BytesIO(data))
        # Только unit fixture получает собственный digest; CLI не имеет обхода pin.
        pin = patch.dict(INSTALLER.RELEASE, sha256=hashlib.sha256(self.archive.read_bytes()).hexdigest())
        pin.start()
        self.addCleanup(pin.stop)
        host = patch.object(INSTALLER, "run_host", side_effect=self.fake_host)
        host.start()
        self.addCleanup(host.stop)

    def fake_host(self, layout, *arguments):
        if arguments == ("--list-runtimes",):
            shared = layout.root / "shared"
            return "\n".join(f"{framework.name} {version.name} [{framework}]"
                             for framework in sorted(shared.glob("*"))
                             for version in sorted(framework.iterdir()) if version.is_dir())
        if arguments == ("--list-sdks",):
            return "\n".join(f"{path.name} [{layout.root / 'sdk'}]" for path in sorted((layout.root / "sdk").glob("*")))
        return "4.0.0"

    def seed(self, versions):
        write(self.root / "dotnet", ELF + b"existing host", 0o755)
        for framework, version in versions:
            write(self.root / "shared" / framework / version / "keep.dll", f"{framework}-{version}".encode())
        write(self.root / "host/fxr/11.0.0/libhostfxr.so", b"existing fxr")
        write(self.root / "sdk/11.0.100/keep.dll", b"existing SDK")
        (self.prefix / "usr/bin/dotnet").symlink_to(self.root / "dotnet")

    def install(self, archive=True):
        layout = INSTALLER.Layout(self.prefix).discover()
        INSTALLER.install(layout, self.archive if archive else None, Path("gateway.dll"), "4.0.0")
        return layout

    def test_fresh_system_is_registered_and_licenses_are_kept(self):
        self.install()
        self.assertEqual((self.prefix / "usr/bin/dotnet").resolve(), self.root / "dotnet")
        self.assertEqual((self.prefix / "etc/dotnet/install_location_riscv64").read_text(), str(self.root) + "\n")
        self.assertTrue((self.root / "licenses/blockpost-dotnet/10.0.16/LICENSE.txt").is_file())

    def test_install_10_beside_11_preserves_every_original_file(self):
        self.seed([(name, "11.0.0") for name in INSTALLER.FRAMEWORKS])
        before = snapshot(self.prefix)
        self.install()
        after = snapshot(self.prefix)
        self.assertTrue(before.items() <= after.items())
        self.assertTrue((self.root / "shared/Microsoft.NETCore.App/10.0.16").is_dir())

    def test_newer_compatible_runtimes_do_not_require_or_extract_an_archive(self):
        self.seed([(name, "10.0.17") for name in INSTALLER.FRAMEWORKS])
        before = snapshot(self.root)
        self.install(archive=False)
        self.assertEqual(snapshot(self.root), before)
        self.assertFalse((self.root / "shared/Microsoft.NETCore.App/10.0.16").exists())

    def test_old_versions_and_existing_target_are_not_overwritten(self):
        self.seed([("Microsoft.NETCore.App", "10.0.16"), ("Microsoft.AspNetCore.App", "10.0.15")])
        before = snapshot(self.root)
        self.install()
        self.assertTrue(before.items() <= snapshot(self.root).items())
        self.assertFalse((self.root / "shared/Microsoft.NETCore.App/10.0.16/System.Private.CoreLib.dll").exists())

    def test_failed_probe_rolls_back_only_new_files(self):
        self.seed([(name, "11.0.0") for name in INSTALLER.FRAMEWORKS])
        before = snapshot(self.prefix)
        original = self.fake_host

        def fail_probe(layout, *arguments):
            if arguments[-1] == "--version":
                raise INSTALLER.InstallationError("injected runtime launch failure")
            return original(layout, *arguments)

        with patch.object(INSTALLER, "run_host", side_effect=fail_probe):
            with self.assertRaisesRegex(INSTALLER.InstallationError, "injected"):
                self.install()
        self.assertEqual(snapshot(self.prefix), before)
        self.assertFalse(list((self.prefix / "usr/share").glob(".blockpost-dotnet-*")))

    def test_failed_fresh_probe_removes_the_new_runtime_root(self):
        with patch.object(INSTALLER, "run_host", side_effect=INSTALLER.InstallationError("injected failure")):
            with self.assertRaises(INSTALLER.InstallationError):
                self.install()
        self.assertFalse(self.root.exists())
        self.assertFalse((self.prefix / "usr/bin/dotnet").exists())

    def test_corrupt_archive_fails_before_system_changes_and_retry_succeeds(self):
        original = self.archive.read_bytes()
        self.archive.write_bytes(original + b"changed")
        before = snapshot(self.prefix)
        with self.assertRaisesRegex(INSTALLER.InstallationError, "SHA-256"):
            self.install()
        self.assertEqual(snapshot(self.prefix), before)
        self.archive.write_bytes(original)
        self.install()

    def test_conflicting_registration_is_rejected(self):
        self.seed([])
        write(self.prefix / "etc/dotnet/install_location_riscv64", b"/another/dotnet\n")
        with self.assertRaisesRegex(INSTALLER.InstallationError, "Conflicting"):
            INSTALLER.Layout(self.prefix).discover()

    def test_user_writable_runtime_root_is_rejected(self):
        self.seed([])
        self.root.chmod(0o777)
        with self.assertRaisesRegex(INSTALLER.InstallationError, "Unsafe"):
            INSTALLER.Layout(self.prefix).discover()

    def test_symlink_runtime_root_is_rejected(self):
        target = self.prefix / "elsewhere"
        target.mkdir()
        self.root.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(INSTALLER.InstallationError, "Unsafe"):
            INSTALLER.Layout(self.prefix).discover()

    def test_version_selection_requires_both_stable_10_frameworks(self):
        for versions, expected in ((["10.0.16", "10.0.16"], True), (["10.0.17", "10.0.18"], True),
                                   (["11.0.0", "11.0.0"], False), (["10.0.16-preview.1", "10.0.16"], False),
                                   (["10.0.15", "10.0.16"], False)):
            with self.subTest(versions=versions):
                lines = {f"{name} {version} [{self.root / 'shared' / name}]"
                         for name, version in zip(INSTALLER.FRAMEWORKS, versions)}
                self.assertEqual(INSTALLER.compatible(lines, self.root), expected)
        self.assertFalse(INSTALLER.compatible({"Microsoft.NETCore.App 10.0.16 [/elsewhere]"}, self.root))

    def test_unsupported_debian_is_rejected(self):
        with patch.object(INSTALLER.platform, "system", return_value="Linux"), \
                patch.object(INSTALLER.platform, "machine", return_value="riscv64"), \
                patch.object(INSTALLER.platform, "freedesktop_os_release", return_value={"ID": "debian", "VERSION_ID": "12"}):
            with self.assertRaisesRegex(INSTALLER.InstallationError, "Debian 13"):
                INSTALLER.require_platform()

    def test_file_publication_can_cross_filesystems(self):
        if not Path("/dev/shm").is_dir() or Path("/dev/shm").stat().st_dev == self.prefix.stat().st_dev:
            self.skipTest("A separate /dev/shm filesystem is required for this integration check")
        with tempfile.TemporaryDirectory(prefix="blockpost-cross-filesystem-", dir="/dev/shm") as source_dir:
            source = Path(source_dir) / "registration"
            write(source, b"registered root\n")
            changes = INSTALLER.Changes(INSTALLER.Layout(self.prefix))
            destination = self.prefix / "etc/dotnet/install_location_riscv64"
            changes.move(source, destination)
            self.assertEqual(destination.read_bytes(), b"registered root\n")
            self.assertFalse(source.exists())
            changes.rollback()
            self.assertFalse(destination.exists())


if __name__ == "__main__":
    if os.geteuid() != 0:
        raise SystemExit("Run these isolated ownership checks as root on Linux")
    unittest.main(verbosity=2)
