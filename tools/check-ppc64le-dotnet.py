"""Проверка вручную установленного исправленного .NET 10.0.16 для PowerPC 64 LE."""

import argparse
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
from pathlib import Path


RELEASE = json.loads(Path(__file__).with_name("ppc64le-dotnet-runtime.json").read_text(encoding="utf-8"))
FRAMEWORKS = ("Microsoft.NETCore.App", "Microsoft.AspNetCore.App")
VERSION = RELEASE["version"]
HOSTFXR_VERSION = RELEASE["hostfxrVersion"]
RELEASE_URL = RELEASE["releaseUrl"]
SAFE_PATH = re.compile(r"^/[A-Za-z0-9._/-]+$")
FORBIDDEN_PREFIXES = ("/home", "/root", "/tmp", "/var/tmp", "/dev", "/proc", "/sys", "/run")
RUNTIME_LINE = re.compile(
    r"(Microsoft\.(?:NETCore|AspNetCore)\.App) ([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?) \[(.+)\]"
)
BLOCKED_ENV = (
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "MONO_ENV_OPTIONS",
    "MONO_PATH",
    "MONO_GAC_PREFIX",
)


class CheckError(Exception):
    pass


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def exists(path):
    return os.path.lexists(path)


def fail_runtime(message):
    raise CheckError(f"{message}. Use the published fixed runtime at {RELEASE_URL}")


def require_representable(path):
    text = str(path)
    if not SAFE_PATH.fullmatch(text) or "//" in text or text.endswith("/"):
        raise CheckError(f"The selected .NET path cannot be represented safely: {text}")
    for prefix in FORBIDDEN_PREFIXES:
        if text == prefix or text.startswith(prefix + "/"):
            raise CheckError(f"The selected .NET path is not a system prefix: {text}")
    return path


def check_directory(path):
    metadata = path.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022
            or metadata.st_mode & 0o005 != 0o005):
        raise CheckError(f"Unsafe or unreadable .NET directory: {path}")


def check_file(path, executable=False):
    metadata = path.lstat()
    needed = 0o005 if executable else 0o004
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022
            or metadata.st_mode & needed != needed):
        raise CheckError(f"Unsafe or unreadable .NET file: {path}")


def check_prefix_tree(root):
    # Полный обход физического префикса до запуска host: каждый каталог и файл
    # должен принадлежать root и быть закрыт от записи группы и остальных.
    # Внутренние символические ссылки и специальные файлы не принимаются;
    # внешние доверенные псевдонимы пути host уже раскрыты resolve_trusted.
    pending = [root]
    while pending:
        current = pending.pop()
        check_directory(current)
        with os.scandir(current) as entries:
            for entry in entries:
                path = Path(entry.path)
                metadata = path.lstat()
                if stat.S_ISLNK(metadata.st_mode) or not (
                        stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode)):
                    raise CheckError(
                        f"The selected .NET prefix contains a symbolic link or special file: {path}")
                if stat.S_ISDIR(metadata.st_mode):
                    pending.append(path)
                else:
                    check_file(path)


def resolve_trusted(path):
    # Доверенные символические ссылки раскрываются только после проверки владельца и прав.
    if not path.is_absolute():
        raise CheckError("--dotnet must be an absolute path")
    current = Path("/")
    pending = list(path.parts[1:])
    followed = 0
    check_directory(current)
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            current = current.parent if current != Path("/") else current
            check_directory(current)
            continue
        check_directory(current)
        nxt = current / part
        if not exists(nxt):
            raise CheckError(f"The selected .NET path does not exist: {path}")
        metadata = nxt.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            if metadata.st_uid != 0:
                raise CheckError(f"Untrusted symbolic link in the selected .NET path: {nxt}")
            followed += 1
            if followed > 40:
                raise CheckError(f"Too many symbolic links in the selected .NET path: {path}")
            target = Path(os.readlink(nxt))
            if target.is_absolute():
                current = Path("/")
                pending = list(target.parts[1:]) + pending
            else:
                pending = list(target.parts) + pending
            continue
        current = nxt
    return current


def require_ppc64le_elf(path):
    with path.open("rb") as source:
        header = source.read(20)
    if header[:7] != b"\x7fELF\x02\x01\x01" or header[18:20] != b"\x15\x00":
        fail_runtime(f"The selected file is not a PowerPC 64 LE executable: {path}")


def contains_text(data, text):
    return text.encode("ascii") in data or text.encode("utf-16le") in data


def host_environment(root):
    # Проверка не должна зависеть от пользовательского roll-forward, Mono-настроек
    # или DOTNET_ROOT, указывающего на совсем другую установку.
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("DOTNET_", "CORECLR_", "COMPlus_"))
                   and key not in BLOCKED_ENV}
    environment.update(LC_ALL="C", DOTNET_ROOT=str(root), DOTNET_ROOT_PPC64LE=str(root),
                       DOTNET_MULTILEVEL_LOOKUP="0", DOTNET_ROLL_FORWARD="LatestPatch",
                       DOTNET_ROLL_FORWARD_TO_PRERELEASE="0")
    return environment


def run_host(host, root, *arguments):
    result = subprocess.run([str(host), *map(str, arguments)], env=host_environment(root),
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise CheckError(f"dotnet {' '.join(map(str, arguments))} failed: {detail}")
    return result.stdout.strip()


def require_frameworks(host, root):
    selected = {}
    for line in run_host(host, root, "--list-runtimes").splitlines():
        match = RUNTIME_LINE.fullmatch(line)
        if not match:
            continue
        name, version, location = match.groups()
        if name not in FRAMEWORKS:
            continue
        if Path(location) != root / "shared" / name:
            fail_runtime(f"The selected host listed {name} from an unexpected location: {location}")
        if not version.startswith("10.0."):
            continue
        if version != VERSION:
            fail_runtime(f"{name} {version} is not the accepted stable 10.0.16 runtime")
        selected[name] = version
    if set(selected) != set(FRAMEWORKS):
        fail_runtime("Both stable Microsoft.NETCore.App and Microsoft.AspNetCore.App 10.0.16 frameworks are required")
    for name in FRAMEWORKS:
        framework_dir = root / "shared" / name / VERSION
        if not framework_dir.is_dir():
            fail_runtime(f"The selected prefix is missing {framework_dir}")
        check_directory(framework_dir)


def require_native_payload(root):
    framework = root / "shared" / "Microsoft.NETCore.App" / VERSION
    for name, digest in RELEASE["nativePayloadSha256"].items():
        path = framework / name
        if not exists(path):
            fail_runtime(f"The selected runtime is missing native payload file {name}")
        resolved = resolve_trusted(path)
        check_file(resolved)
        if name.endswith(".so"):
            require_ppc64le_elf(resolved)
            # Короткие файлы не являются полной native-нагрузкой принятой сборки.
            if resolved.stat().st_size < 4096:
                fail_runtime(f"Native payload file {name} is a placeholder, not the accepted ppc64le build")
        if sha256(resolved) != digest:
            fail_runtime(f"Native payload file {name} does not match the accepted fixed ppc64le runtime")
    coreclr = resolve_trusted(framework / "libcoreclr.so")
    data = coreclr.read_bytes()
    if not contains_text(data, RELEASE["nativeFileVersion"]):
        fail_runtime("The selected libcoreclr.so does not contain native file version 10.0.1626.62801")
    source_id = RELEASE["nativeSourceId"]
    source_revision = RELEASE["nativeSourceRevision"]
    if not (contains_text(data, source_id) or contains_text(data, source_revision)):
        fail_runtime("The selected libcoreclr.so does not contain the accepted native source revision")


def inspect_runtime(dotnet):
    host = resolve_trusted(Path(dotnet))
    require_representable(host)
    if host.name != "dotnet":
        raise CheckError("Expected the native dotnet host executable, not a wrapper or directory")
    check_file(host, executable=True)
    require_ppc64le_elf(host)
    root = host.parent
    require_representable(root)
    check_directory(root)
    hostfxr = root / "host" / "fxr" / HOSTFXR_VERSION / "libhostfxr.so"
    if not exists(hostfxr):
        fail_runtime(f"The selected prefix is missing host/fxr/{HOSTFXR_VERSION}/libhostfxr.so")
    resolved_fxr = resolve_trusted(hostfxr)
    check_file(resolved_fxr)
    require_ppc64le_elf(resolved_fxr)
    for relative in (f"shared/Microsoft.NETCore.App/{VERSION}/System.Private.CoreLib.dll",
                     f"shared/Microsoft.AspNetCore.App/{VERSION}/Microsoft.AspNetCore.dll"):
        path = root / relative
        if not exists(path):
            fail_runtime(f"The selected prefix is missing {relative}")
        check_file(resolve_trusted(path))
    require_native_payload(root)
    check_prefix_tree(root)
    require_frameworks(host, root)
    return host, root


def probe_gateway(host, root, gateway, gateway_version):
    if run_host(host, root, gateway, "--version") != gateway_version:
        raise CheckError("Gateway could not start with the required version on the selected .NET host")


def require_platform():
    if platform.system() != "Linux" or platform.machine() != "ppc64le":
        raise CheckError("The PowerPC .NET checker supports Linux ppc64le only")
    if os.geteuid() != 0:
        raise CheckError("Run the installer as root")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", required=True)
    parser.add_argument("--gateway", type=Path)
    parser.add_argument("--gateway-version")
    args = parser.parse_args()
    require_platform()
    if (args.gateway is None) != (args.gateway_version is None):
        parser.error("--gateway and --gateway-version must be used together")
    host, root = inspect_runtime(args.dotnet)
    if args.gateway is not None:
        if not args.gateway.is_file() or not args.gateway_version:
            raise CheckError("Gateway probe requires an existing application DLL and version")
        probe_gateway(host, root, args.gateway.resolve(strict=True), args.gateway_version)
    print(host)
    print(root)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (CheckError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"BlockPost installer: {error}", file=sys.stderr)
        sys.exit(1)
