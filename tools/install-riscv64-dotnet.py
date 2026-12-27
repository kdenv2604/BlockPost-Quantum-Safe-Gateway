"""Системная установка проверенного .NET без замены существующих SDK и хоста."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath


RELEASE = json.loads(Path(__file__).with_name("riscv64-dotnet-release.json").read_text(encoding="utf-8"))
FRAMEWORKS = ("Microsoft.NETCore.App", "Microsoft.AspNetCore.App")
VERSION = RELEASE["version"]


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def exists(path):
    return os.path.lexists(path)


class InstallationError(Exception):
    pass


class Layout:
    def __init__(self, prefix=Path("/")):
        self.prefix = prefix
        self.command = prefix / "usr/bin/dotnet"
        self.registrations = [prefix / "etc/dotnet" / name for name in
                              ("install_location_riscv64", "install_location")]
        self.root = None

    def safe(self, path):
        if not path.is_relative_to(self.prefix):
            raise InstallationError(f".NET path is outside the system root: {path}")
        for item in (path, *path.parents):
            metadata = item.lstat()
            if (metadata.st_uid != 0 or metadata.st_mode & 0o022 or stat.S_ISLNK(metadata.st_mode)
                    or not (stat.S_ISDIR(metadata.st_mode) or stat.S_ISREG(metadata.st_mode))):
                raise InstallationError(f"Unsafe .NET installation path: {item}")
            if item == self.prefix:
                break

    def discover(self):
        roots = set()
        for command in (self.command, self.prefix / "usr/local/bin/dotnet"):
            if exists(command):
                self.safe(command.parent)
                if command.lstat().st_uid != 0:
                    raise InstallationError(f"The system dotnet command is not owned by root: {command}")
                host = command.resolve(strict=True)
                self.safe(host)
                if host.name != "dotnet":
                    raise InstallationError(f"Expected a native dotnet host, not a wrapper: {command}")
                roots.add(host.parent)
        for registration in self.registrations:
            if exists(registration):
                self.safe(registration)
                value = registration.read_text(encoding="utf-8").rstrip("\n")
                path = Path(value)
                if not path.is_absolute() or str(path) != value:
                    raise InstallationError(f"Invalid .NET installation registration: {registration}")
                roots.add(path)
        if not roots:
            for path in (self.prefix / "usr/share/dotnet", self.prefix / "usr/local/share/dotnet"):
                if exists(path):
                    roots.add(path)
        if len(roots) > 1:
            raise InstallationError("Conflicting system .NET locations; align the system command and registrations first")
        self.root = next(iter(roots), self.prefix / "usr/share/dotnet")
        if exists(self.root):
            self.safe(self.root)
            host = self.root / "dotnet"
            self.safe(host)
            with host.open("rb") as source:
                header = source.read(20)
            if (header[:7] != b"\x7fELF\x02\x01\x01" or header[18:20] != b"\xf3\x00"
                    or not os.access(host, os.X_OK)):
                raise InstallationError(f"The system dotnet host is not a RISC-V 64 executable: {host}")
        else:
            self.safe(self.root.parent)
        return self


def run_host(layout, *arguments):
    # Проверка не должна зависеть от пользовательского roll-forward, startup hooks
    # или DOTNET_ROOT, указывающего на совсем другую установку.
    environment = {key: value for key, value in os.environ.items()
                   if not key.startswith(("DOTNET_", "CORECLR_", "COMPlus_"))
                   and key not in ("LD_PRELOAD", "LD_LIBRARY_PATH")}
    environment.update(LC_ALL="C", DOTNET_ROOT=str(layout.root), DOTNET_ROOT_RISCV64=str(layout.root),
                       DOTNET_MULTILEVEL_LOOKUP="0", DOTNET_ROLL_FORWARD="LatestPatch")
    result = subprocess.run([str(layout.root / "dotnet"), *map(str, arguments)], env=environment,
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise InstallationError(f"dotnet {' '.join(map(str, arguments))} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def inventory(layout):
    if not exists(layout.root / "dotnet"):
        return set(), set()
    runtimes = set(run_host(layout, "--list-runtimes").splitlines())
    sdks = set(run_host(layout, "--list-sdks").splitlines())
    return runtimes, sdks


def compatible(runtimes, root):
    available = set()
    for line in runtimes:
        match = re.fullmatch(r"(Microsoft\.(?:NETCore|AspNetCore)\.App) 10\.0\.(0|[1-9][0-9]*) \[(.+)\]", line)
        if match and int(match[2]) >= 16 and Path(match[3]) == root / "shared" / match[1]:
            available.add(match[1])
    return available == set(FRAMEWORKS)


class Changes:
    """Откат затрагивает только новые объекты данного запуска; старые файлы не пишутся."""

    def __init__(self, layout):
        self.layout = layout
        self.files = []
        self.trees = []
        self.directories = []

    def directory(self, path):
        if exists(path):
            self.layout.safe(path)
            if not path.is_dir():
                raise InstallationError(f"Expected a directory: {path}")
        else:
            self.directory(path.parent)
            path.mkdir(mode=0o755)
            self.directories.append(path)

    def move(self, source, destination, tree=False):
        self.directory(destination.parent)
        if exists(destination):
            self.layout.safe(destination)
            if tree and not destination.is_dir():
                raise InstallationError(f"Expected a directory: {destination}")
            return
        # Установщик держит общий flock. Не запускать одновременно с другим
        # установщиком .NET: замены существующего host/SDK здесь намеренно нет.
        if tree:
            source.rename(destination)
            self.trees.append(destination)
        else:
            # /etc и /usr могут находиться на разных разделах. Временный файл
            # создаётся рядом с назначением; link публикует его без перезаписи.
            with tempfile.NamedTemporaryFile(prefix=".blockpost-", dir=destination.parent, delete=False) as output:
                temporary = Path(output.name)
                try:
                    with source.open("rb") as content:
                        shutil.copyfileobj(content, output)
                    output.flush()
                    os.fchmod(output.fileno(), stat.S_IMODE(source.stat().st_mode) & 0o755)
                    os.fsync(output.fileno())
                    os.link(temporary, destination)
                    self.files.append(destination)
                finally:
                    temporary.unlink()
            source.unlink()

    def rollback(self):
        for path in reversed(self.files):
            path.unlink()
        for path in reversed(self.trees):
            shutil.rmtree(path)
        for path in reversed(self.directories):
            path.rmdir()


def unpack_runtime(archive, destination):
    if sha256(archive) != RELEASE["sha256"]:
        raise InstallationError("The .NET archive does not match the pinned published SHA-256")
    with tarfile.open(archive, "r:gz") as package:
        names = set()
        for entry in package.getmembers():
            name = PurePosixPath(entry.name)
            if (name.is_absolute() or ".." in name.parts or name in names
                    or not (entry.isfile() or entry.isdir())):
                raise InstallationError(f"Unsafe .NET archive entry: {entry.name}")
            names.add(name)
        package.extractall(destination, filter="data")
    for name in ("dotnet", "LICENSE.txt", "ThirdPartyNotices.txt", f"host/fxr/{VERSION}/libhostfxr.so",
                 f"shared/Microsoft.NETCore.App/{VERSION}/System.Private.CoreLib.dll",
                 f"shared/Microsoft.AspNetCore.App/{VERSION}/Microsoft.AspNetCore.dll"):
        if not (destination / name).is_file():
            raise InstallationError(f"The published .NET archive is missing {name}")


def install(layout, archive, gateway, gateway_version):
    before_runtimes, before_sdks = inventory(layout)
    host = layout.root / "dotnet"
    original_host = sha256(host) if exists(host) else None
    required = not compatible(before_runtimes, layout.root)
    if required and archive is None:
        raise InstallationError("Compatible .NET 10 runtimes are missing; a verified runtime archive is required")
    changes = Changes(layout)
    # staging находится на том же разделе, что выбранная системная установка.
    with tempfile.TemporaryDirectory(prefix=".blockpost-dotnet-", dir=layout.root.parent) as temporary:
        stage = Path(temporary)
        try:
            if required:
                unpack_runtime(archive, stage / "runtime")
                content = stage / "runtime"
                changes.directory(layout.root)
                changes.move(content / "dotnet", host)
                for part in (f"host/fxr/{VERSION}", *(f"shared/{name}/{VERSION}" for name in FRAMEWORKS)):
                    changes.move(content / part, layout.root / part, tree=True)
                notices = stage / "notices"
                notices.mkdir(mode=0o755)
                for name in ("LICENSE.txt", "ThirdPartyNotices.txt"):
                    shutil.copyfile(content / name, notices / name)
                (notices / "release.json").write_text(json.dumps(RELEASE, indent=2) + "\n", encoding="utf-8")
                changes.move(notices, layout.root / "licenses/blockpost-dotnet" / VERSION, tree=True)
            after_runtimes, after_sdks = inventory(layout)
            if (not compatible(after_runtimes, layout.root) or not before_runtimes <= after_runtimes
                    or before_sdks != after_sdks or (original_host is not None and sha256(host) != original_host)):
                raise InstallationError("The .NET installation did not preserve the host, SDKs and existing runtimes")
            if run_host(layout, gateway, "--version") != gateway_version:
                raise InstallationError("Gateway could not start with the required version on the system .NET host")
            if not exists(layout.command):
                changes.directory(layout.command.parent)
                layout.command.symlink_to(host)
                changes.files.append(layout.command)
            registration = layout.registrations[0]
            if not exists(registration):
                location = stage / "install_location_riscv64"
                location.write_text(str(layout.root) + "\n", encoding="utf-8")
                changes.move(location, registration)
        except BaseException:
            changes.rollback()
            raise
    print(f"System .NET ready at {layout.root}: compatible .NET/ASP.NET 10 runtimes; existing host and SDKs preserved.")


def require_platform():
    if platform.system() != "Linux" or platform.machine() != "riscv64":
        raise InstallationError("Automatic .NET installation supports Debian 13 RISC-V 64 only")
    release = platform.freedesktop_os_release()
    if release.get("ID") != "debian" or release.get("VERSION_ID") != "13":
        raise InstallationError("Automatic .NET installation supports Debian 13 RISC-V 64 only")
    if os.geteuid() != 0:
        raise InstallationError("Run the installer as root")


def main():
    os.umask(0o022)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--release-info", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--install", action="store_true")
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--gateway", type=Path)
    parser.add_argument("--gateway-version")
    args = parser.parse_args()
    if args.release_info:
        print(RELEASE["url"], RELEASE["archive"], RELEASE["sha256"], RELEASE["manifestSha256"])
        return 0
    require_platform()
    layout = Layout().discover()
    if args.check:
        return 0 if compatible(inventory(layout)[0], layout.root) else 3
    if args.gateway is None or not args.gateway.is_file() or not args.gateway_version:
        parser.error("--install requires --gateway and --gateway-version")
    install(layout, args.archive, args.gateway.resolve(strict=True), args.gateway_version)
    return 0


if __name__ == "__main__":
    def interrupted(signum, frame):
        raise InstallationError(f"Installation interrupted by signal {signum}")

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, interrupted)
    try:
        sys.exit(main())
    except (InstallationError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        print(f"BlockPost .NET installer: {error}", file=sys.stderr)
        sys.exit(1)
