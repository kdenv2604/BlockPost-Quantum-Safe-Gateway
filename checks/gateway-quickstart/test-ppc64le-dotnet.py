"""Модульные проверки выбора вручную установленного PowerPC .NET.

Запуск: sudo python3 -I -B checks/gateway-quickstart/test-ppc64le-dotnet.py
Фикстуры синтетические. Настоящий процесс dotnet не запускается.
Временный префикс допускается только внутри теста; боевая политика путей
проверяется отдельно и без послаблений.
"""

import hashlib
import importlib.util
import os
import stat
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "ppc64le_dotnet_checker", ROOT / "tools/check-ppc64le-dotnet.py")
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)

# ELF64 LE, e_machine = EM_PPC64 (0x15).
PPC64LE_ELF = b"\x7fELF\x02\x01\x01" + bytes(11) + b"\x15\x00"
# Тот же заголовок, но машина RISC-V: helper обязан отвергнуть архитектуру.
RISCV_ELF = b"\x7fELF\x02\x01\x01" + bytes(11) + b"\xf3\x00"
NATIVE_DIR = Path("shared/Microsoft.NETCore.App") / CHECKER.VERSION
CORECLR_MARKERS = (
    CHECKER.RELEASE["nativeFileVersion"].encode("ascii")
    + b"\0"
    + CHECKER.RELEASE["nativeSourceRevision"].encode("ascii")
)


def write(path, data=b"original", mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def pad_elf(header, extra=b"", size=4096):
    body = header + extra
    if len(body) < size:
        body += bytes(size - len(body))
    return body


def snapshot_hashes(mapping):
    return {name: hashlib.sha256(data).hexdigest() for name, data in mapping.items()}


@contextmanager
def temporary_fixture_allowance(fixture_root):
    """Снимает только запрет /tmp и проверку предков вне фикстуры.

    Сама фикстура по-прежнему проходит настоящие проверки владельца, режима,
    ELF, хешей и framework. Боевые пути /tmp и /home здесь не участвуют.
    """
    fixture_root = fixture_root.resolve()
    original_forbidden = CHECKER.FORBIDDEN_PREFIXES
    original_check_directory = CHECKER.check_directory

    def check_directory(path):
        current = Path(path)
        if current in fixture_root.parents:
            metadata = current.lstat()
            if not stat.S_ISDIR(metadata.st_mode):
                raise CHECKER.CheckError(f"Unsafe or unreadable .NET directory: {current}")
            return
        return original_check_directory(current)

    CHECKER.FORBIDDEN_PREFIXES = tuple(
        prefix for prefix in original_forbidden if prefix not in ("/tmp", "/var/tmp"))
    CHECKER.check_directory = check_directory
    try:
        yield
    finally:
        CHECKER.check_directory = original_check_directory
        CHECKER.FORBIDDEN_PREFIXES = original_forbidden


class CheckerFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="blockpost-ppc64le-dotnet-")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.base.chmod(0o755)
        self.prefix = self.base / "runtime"
        self.host = self.prefix / "dotnet"
        self.payload = {}
        self.build_complete_prefix()
        hashes = {
            name: hashlib.sha256((self.prefix / NATIVE_DIR / name).read_bytes()).hexdigest()
            for name in CHECKER.RELEASE["nativePayloadSha256"]
        }
        # Подмена только тестовых digest в памяти процесса. CLI helper и JSON на диске не меняются.
        pin = patch.dict(CHECKER.RELEASE["nativePayloadSha256"], hashes, clear=True)
        pin.start()
        self.addCleanup(pin.stop)
        host = patch.object(CHECKER, "run_host", side_effect=self.fake_host)
        host.start()
        self.addCleanup(host.stop)
        self.runtime_lines = None
        self.gateway_version = "4.0.0"

    def native_bytes(self, name):
        extra = CORECLR_MARKERS if name == "libcoreclr.so" else name.encode("ascii")
        if name.endswith(".so"):
            return pad_elf(PPC64LE_ELF, extra)
        return b"!<arch>\n" + extra + bytes(64)

    def build_complete_prefix(self):
        write(self.host, PPC64LE_ELF + b"synthetic-host", 0o755)
        write(self.prefix / "host/fxr" / CHECKER.HOSTFXR_VERSION / "libhostfxr.so",
              PPC64LE_ELF + b"synthetic-hostfxr", 0o644)
        write(self.prefix / "shared/Microsoft.NETCore.App" / CHECKER.VERSION / "System.Private.CoreLib.dll",
              b"synthetic-corelib")
        write(self.prefix / "shared/Microsoft.AspNetCore.App" / CHECKER.VERSION / "Microsoft.AspNetCore.dll",
              b"synthetic-aspnet")
        for name in CHECKER.RELEASE["nativePayloadSha256"]:
            data = self.native_bytes(name)
            self.payload[name] = data
            write(self.prefix / NATIVE_DIR / name, data, 0o644)
        for directory in [self.prefix, *self.prefix.rglob("*")]:
            if directory.is_dir():
                directory.chmod(0o755)

    def fake_host(self, host, root, *arguments):
        if arguments == ("--list-runtimes",):
            if self.runtime_lines is not None:
                return self.runtime_lines
            return "\n".join(
                f"{name} {CHECKER.VERSION} [{root / 'shared' / name}]"
                for name in CHECKER.FRAMEWORKS)
        if len(arguments) == 2 and arguments[1] == "--version":
            return self.gateway_version
        raise AssertionError(f"unexpected synthetic host arguments: {arguments}")

    def inspect(self, path=None):
        with temporary_fixture_allowance(self.prefix):
            return CHECKER.inspect_runtime(str(path or self.host))


class Ppc64leDotnetChecks(CheckerFixture):
    def test_known_good_complete_payload_is_accepted(self):
        host, root = self.inspect()
        self.assertEqual(host, self.host)
        self.assertEqual(root, self.prefix)
        self.assertEqual(host.name, "dotnet")

    def test_native_hash_missing_file_and_placeholder_are_rejected(self):
        coreclr = self.prefix / NATIVE_DIR / "libcoreclr.so"
        original = coreclr.read_bytes()
        with self.subTest("wrong-hash"):
            coreclr.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            with self.assertRaisesRegex(CHECKER.CheckError, "does not match the accepted"):
                self.inspect()
            coreclr.write_bytes(original)
        missing = self.prefix / NATIVE_DIR / "libmono-component-debugger.so"
        payload = missing.read_bytes()
        with self.subTest("missing-component"):
            missing.unlink()
            with self.assertRaisesRegex(CHECKER.CheckError, "missing native payload file"):
                self.inspect()
            write(missing, payload)
        with self.subTest("placeholder"):
            short = PPC64LE_ELF + CORECLR_MARKERS
            write(coreclr, short)
            with patch.dict(CHECKER.RELEASE["nativePayloadSha256"],
                            {"libcoreclr.so": hashlib.sha256(short).hexdigest()}):
                with self.assertRaisesRegex(CHECKER.CheckError, "placeholder"):
                    self.inspect()
            write(coreclr, original)

    def test_wrong_elf_architecture_is_rejected(self):
        with self.subTest("host"):
            write(self.host, RISCV_ELF + b"synthetic-host", 0o755)
            with self.assertRaisesRegex(CHECKER.CheckError, "not a PowerPC 64 LE executable"):
                self.inspect()
            write(self.host, PPC64LE_ELF + b"synthetic-host", 0o755)
        hostfxr = self.prefix / "host/fxr" / CHECKER.HOSTFXR_VERSION / "libhostfxr.so"
        with self.subTest("hostfxr"):
            write(hostfxr, RISCV_ELF + b"synthetic-hostfxr")
            with self.assertRaisesRegex(CHECKER.CheckError, "not a PowerPC 64 LE executable"):
                self.inspect()
            write(hostfxr, PPC64LE_ELF + b"synthetic-hostfxr")
        coreclr = self.prefix / NATIVE_DIR / "libcoreclr.so"
        with self.subTest("native-payload"):
            data = pad_elf(RISCV_ELF, CORECLR_MARKERS)
            write(coreclr, data)
            with patch.dict(CHECKER.RELEASE["nativePayloadSha256"],
                            {"libcoreclr.so": hashlib.sha256(data).hexdigest()}):
                with self.assertRaisesRegex(CHECKER.CheckError, "not a PowerPC 64 LE executable"):
                    self.inspect()

    def test_coreclr_file_version_or_source_mismatch_is_rejected(self):
        coreclr = self.prefix / NATIVE_DIR / "libcoreclr.so"
        cases = {
            "fileversion-42": pad_elf(PPC64LE_ELF, b"42.42.42.42\0" + CHECKER.RELEASE["nativeSourceRevision"].encode()),
            "missing-fileversion": pad_elf(PPC64LE_ELF, CHECKER.RELEASE["nativeSourceRevision"].encode()),
            "source-mismatch": pad_elf(PPC64LE_ELF, CHECKER.RELEASE["nativeFileVersion"].encode() + b"\0deadbeef"),
        }
        for name, data in cases.items():
            with self.subTest(name):
                write(coreclr, data)
                with patch.dict(CHECKER.RELEASE["nativePayloadSha256"],
                                {"libcoreclr.so": hashlib.sha256(data).hexdigest()}):
                    with self.assertRaises(CHECKER.CheckError):
                        self.inspect()

    def test_missing_or_wrong_frameworks_are_rejected(self):
        aspnet = self.prefix / "shared/Microsoft.AspNetCore.App" / CHECKER.VERSION / "Microsoft.AspNetCore.dll"
        with self.subTest("missing-managed-file"):
            aspnet.unlink()
            with self.assertRaisesRegex(CHECKER.CheckError, "missing shared/Microsoft.AspNetCore.App"):
                self.inspect()
            write(aspnet, b"synthetic-aspnet")
        with self.subTest("wrong-version"):
            self.runtime_lines = "\n".join(
                f"{name} 10.0.15 [{self.prefix / 'shared' / name}]" for name in CHECKER.FRAMEWORKS)
            with self.assertRaisesRegex(CHECKER.CheckError, "10.0.16"):
                self.inspect()
        with self.subTest("wrong-location"):
            self.runtime_lines = "\n".join(
                f"{name} {CHECKER.VERSION} [/usr/lib64/dotnet/shared/{name}]" for name in CHECKER.FRAMEWORKS)
            with self.assertRaisesRegex(CHECKER.CheckError, "unexpected location"):
                self.inspect()
        with self.subTest("missing-framework-directory"):
            self.runtime_lines = None
            framework = self.prefix / "shared/Microsoft.AspNetCore.App" / CHECKER.VERSION
            backup = self.base / "aspnet-backup"
            framework.rename(backup)
            try:
                with self.assertRaisesRegex(CHECKER.CheckError, "missing"):
                    self.inspect()
            finally:
                backup.rename(framework)

    def test_untrusted_or_inaccessible_prefix_and_host_are_rejected(self):
        with self.subTest("world-writable-prefix"):
            self.prefix.chmod(0o777)
            with self.assertRaisesRegex(CHECKER.CheckError, "Unsafe or unreadable .NET directory"):
                self.inspect()
            self.prefix.chmod(0o755)
        with self.subTest("unreadable-host"):
            self.host.chmod(0o100)
            with self.assertRaisesRegex(CHECKER.CheckError, "Unsafe or unreadable .NET file"):
                self.inspect()
            self.host.chmod(0o755)
        with self.subTest("missing-host"):
            with self.assertRaisesRegex(CHECKER.CheckError, "does not exist"):
                self.inspect(self.prefix / "missing-dotnet")
        alias = self.base / "alias"
        alias.mkdir()
        alias.chmod(0o755)
        link = alias / "dotnet"
        link.symlink_to(self.host)
        with self.subTest("untrusted-symlink"):
            os.chown(link, 65534, 65534, follow_symlinks=False)
            with temporary_fixture_allowance(self.base):
                with self.assertRaisesRegex(CHECKER.CheckError, "Untrusted symbolic link"):
                    CHECKER.inspect_runtime(str(link))
            os.chown(link, 0, 0, follow_symlinks=False)

    def test_trusted_symlink_is_normalized_to_canonical_host(self):
        alias = self.base / "trusted-alias"
        alias.mkdir()
        alias.chmod(0o755)
        link = alias / "dotnet"
        link.symlink_to(self.host)
        with temporary_fixture_allowance(self.base):
            host, root = CHECKER.inspect_runtime(str(link))
        self.assertEqual(host, self.host.resolve())
        self.assertEqual(root, self.prefix.resolve())
        self.assertFalse(host.is_symlink())

    def test_untrusted_extra_managed_assembly_is_rejected_before_host(self):
        extra = (self.prefix / "shared/Microsoft.NETCore.App" / CHECKER.VERSION
                 / "Untrusted.Extra.dll")
        write(extra, b"synthetic-untrusted-managed", 0o666)
        os.chown(extra, 65534, 65534)
        host_calls = []

        def tracking_host(host, root, *arguments):
            host_calls.append(arguments)
            return self.fake_host(host, root, *arguments)

        with patch.object(CHECKER, "run_host", side_effect=tracking_host):
            with self.assertRaisesRegex(CHECKER.CheckError, "Unsafe or unreadable .NET file"):
                self.inspect()
        self.assertFalse(host_calls)

    def test_gateway_version_probe_requires_exact_version(self):
        gateway = self.base / "BlockPost.Gateway.dll"
        write(gateway, b"synthetic-gateway")
        host, root = self.inspect()
        with temporary_fixture_allowance(self.prefix):
            CHECKER.probe_gateway(host, root, gateway, "4.0.0")
            self.gateway_version = "4.0.1"
            with self.assertRaisesRegex(CHECKER.CheckError, "required version"):
                CHECKER.probe_gateway(host, root, gateway, "4.0.0")

    def test_host_environment_sanitizes_mono_and_dotnet_overrides(self):
        polluted = {
            "PATH": "/usr/bin",
            "LD_PRELOAD": "/tmp/evil.so",
            "LD_LIBRARY_PATH": "/tmp/lib",
            "MONO_ENV_OPTIONS": "--trace",
            "MONO_PATH": "/tmp/mono",
            "MONO_GAC_PREFIX": "/tmp/gac",
            "DOTNET_ROOT": "/usr/lib64/dotnet",
            "DOTNET_ROLL_FORWARD": "LatestMajor",
            "CORECLR_ENABLE_PROFILING": "1",
            "COMPlus_ReadyToRun": "0",
        }
        with patch.dict(os.environ, polluted, clear=False):
            environment = CHECKER.host_environment(self.prefix)
        for key in ("LD_PRELOAD", "LD_LIBRARY_PATH", "MONO_ENV_OPTIONS", "MONO_PATH",
                    "MONO_GAC_PREFIX", "CORECLR_ENABLE_PROFILING", "COMPlus_ReadyToRun"):
            self.assertNotIn(key, environment)
        self.assertEqual(environment["DOTNET_ROOT"], str(self.prefix))
        self.assertEqual(environment["DOTNET_ROOT_PPC64LE"], str(self.prefix))
        self.assertEqual(environment["DOTNET_MULTILEVEL_LOOKUP"], "0")
        self.assertEqual(environment["DOTNET_ROLL_FORWARD"], "LatestPatch")
        self.assertEqual(environment["DOTNET_ROLL_FORWARD_TO_PRERELEASE"], "0")
        self.assertEqual(environment["LC_ALL"], "C")
        self.assertEqual(environment["PATH"], "/usr/bin")

    def test_real_path_policy_rejects_temporary_home_and_unsafe_text(self):
        self.assertIn("/tmp", CHECKER.FORBIDDEN_PREFIXES)
        self.assertIn("/home", CHECKER.FORBIDDEN_PREFIXES)
        for path in ("/tmp/dotnet", "/var/tmp/dotnet", "/home/user/dotnet", "/root/dotnet",
                     "/run/dotnet", "relative/dotnet",
                     "/opt/blockpost dotnet/dotnet"):
            with self.subTest(path=path):
                with self.assertRaises(CHECKER.CheckError):
                    if not str(path).startswith("/"):
                        CHECKER.resolve_trusted(Path(path))
                    else:
                        CHECKER.require_representable(Path(path))
        accepted = CHECKER.require_representable(Path("/opt/blockpost-dotnet/10.0.16/dotnet"))
        self.assertEqual(str(accepted), "/opt/blockpost-dotnet/10.0.16/dotnet")
        trailing_slash_host = Path("/opt/blockpost-dotnet/10.0.16/dotnet/")
        self.assertEqual(str(trailing_slash_host), "/opt/blockpost-dotnet/10.0.16/dotnet")
        self.assertEqual(
            str(CHECKER.require_representable(trailing_slash_host)),
            "/opt/blockpost-dotnet/10.0.16/dotnet")

    def test_platform_requires_linux_ppc64le_root(self):
        with patch.object(CHECKER.platform, "system", return_value="Linux"), \
                patch.object(CHECKER.platform, "machine", return_value="x86_64"), \
                patch.object(CHECKER.os, "geteuid", return_value=0):
            with self.assertRaisesRegex(CHECKER.CheckError, "ppc64le"):
                CHECKER.require_platform()
        with patch.object(CHECKER.platform, "system", return_value="Linux"), \
                patch.object(CHECKER.platform, "machine", return_value="ppc64le"), \
                patch.object(CHECKER.os, "geteuid", return_value=1000):
            with self.assertRaisesRegex(CHECKER.CheckError, "root"):
                CHECKER.require_platform()


if __name__ == "__main__":
    if os.name != "posix" or os.geteuid() != 0:
        raise SystemExit("Run these isolated ownership checks as root on Linux")
    unittest.main(verbosity=2)
