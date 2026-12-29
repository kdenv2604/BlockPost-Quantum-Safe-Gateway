"""Полная проверка неизменённого PowerPC-установщика в одноразовых chroot.

Usage:
  sudo python3 -I -B checks/gateway-quickstart/check-full-ppc64le-installer.py \\
    --source /absolute/path/to/candidate-checkout \\
    --archive /absolute/path/to/BlockPost-Quantum-Safe-Gateway-4.0.1-linux-ppc64le-QEMU.tar.gz \\
    --archive-sha256 <64 lowercase hex digest from the clean-build packer receipt> \\
    --runtime /opt/blockpost-dotnet/10.0.16 \\
    --output /absolute/path/to/new-private-directory

Ожидаемый SHA-256 архива берётся из квитанции чистой сборки упаковщика.
Запускать только от root в одноразовой ВМ AlmaLinux 10.3 ppc64le.
Runtime ставится вручную; установщик его не скачивает и не копирует.
HTTPS слушает только 127.0.0.1:443. github.com подменяется только в
свежем /etc/hosts дочернего chroot. Ключи и CA одноразовые, не production.
Служба Gateway не стартует, протокольные проверки не выполняются.
"""

import argparse
import hashlib
import http.server
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import tarfile
import threading
import time
import traceback
from pathlib import Path


RUNTIME_PREFIX = Path("/opt/blockpost-dotnet/10.0.16")
RUNTIME_HOST = RUNTIME_PREFIX / "dotnet"
VENDOR_HOST = Path("/usr/bin/dotnet")
VENDOR_DOTNET = Path("/usr/lib64/dotnet/dotnet")
VENDOR_CORECLR = Path("/usr/lib64/dotnet/shared/Microsoft.NETCore.App/10.0.16/libcoreclr.so")
VENDOR_HASHES = {
    VENDOR_DOTNET: "ff94b0e48ba1fb617d917c6ac11db00645dd3cfc64ba5a7676e99a4f89e47fd2",
    VENDOR_CORECLR: "4a5b2e0afd3f7b24794cbbdfee21b6d563057300968db4e527d65905144e7744",
}
CANDIDATE_HASHES = {
    "install.sh": "9cdd91bd6a6f83d9d7e12e32d0a9f1ec0ce7ac1f3d7dc7ab889bf426d300f55e",
    "tools/check-ppc64le-dotnet.py": "7d4b85d4894df3ca0daba6ff13d7cf885f53bf9a26c68cb9ca8c3254e7960552",
    "tools/ppc64le-dotnet-runtime.json": "9749502a01afd7ec5c072090e197c3e0e3c6e29496ed148ad70195f433a9e9a1",
    "tools/release-verification.sh": "bf9d3901fe8e67f09acfe896bb0728aeab672bde0838f54e3b995fdcf0f9aab5",
}
BLOCKPOST_VERSION = "4.0.1"
BLOCK_ARCHIVE = f"BlockPost-Quantum-Safe-Gateway-{BLOCKPOST_VERSION}-linux-ppc64le-QEMU.tar.gz"
SUMS = "SHA384SUMS"
SCHEMES = {"slhdsa-shake-256s": "SLH-DSA-SHAKE-256s", "mldsa87": "ML-DSA-87"}
RELEASE_PREFIX = f"/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/download/v{BLOCKPOST_VERSION}/"
SYSTEM_GUARD = ("/", "/usr", "/etc", "/opt", "/var", "/run", "/boot", "/dev", "/proc", "/sys")
REPORT = {
    "coverage": "AlmaLinux 10.3 ppc64le; manual runtime prefix; disposable HTTPS/signing fixtures",
    "status": "RUNNING",
    "servicesStarted": False,
    "protocolTests": False,
    "checks": [],
}


def sha(path, algorithm="sha256"):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def run(arguments, *, timeout=600, env=None):
    return subprocess.run(list(map(str, arguments)), env=env or host_environment(),
                          capture_output=True, text=True, timeout=timeout, check=True).stdout.strip()


def host_environment():
    return {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LC_ALL": "C"}


def child_environment():
    environment = host_environment()
    environment["CURL_CA_BUNDLE"] = "/fixture/ca.pem"
    return environment


def save_report(output):
    (output / "RESULT.json").write_text(json.dumps(REPORT, indent=2) + "\n")


def passed(output, name, **details):
    REPORT["checks"].append({"name": name, "result": "PASS", **details})
    save_report(output)
    print("PASS", name, flush=True)


def file_inventory(root):
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() or path.is_symlink():
            info = path.lstat()
            result[path.relative_to(root).as_posix()] = {
                "content": str(path.readlink()) if path.is_symlink() else sha(path),
                "mode": oct(info.st_mode & 0o777),
                "uid": info.st_uid,
                "gid": info.st_gid,
            }
    return result


def tree_digest(root):
    digest = hashlib.sha256()
    for relative, item in file_inventory(root).items():
        digest.update(relative.encode() + b"\0" + item["content"].encode() + b"\0")
    return digest.hexdigest()


def parse_os_release(path):
    values = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key] = value.strip().strip('"')
    return values


def require_absolute_existing(path, label, directory=False):
    if not path.is_absolute():
        raise SystemExit(f"{label} must be an absolute path")
    if directory and not path.is_dir():
        raise SystemExit(f"{label} is not a directory: {path}")
    if not directory and not path.is_file():
        raise SystemExit(f"{label} is not a file: {path}")
    return path


def require_root_safe_directory(path):
    info = path.lstat()
    if path.is_symlink() or not path.is_dir() or info.st_uid != 0 or info.st_mode & 0o022:
        raise SystemExit(f"unsafe directory: {path}")


def port_in_use(host, port):
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((host, port))
        return False
    except OSError:
        return True
    finally:
        probe.close()


def mounted_targets():
    targets = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split()
        if len(fields) >= 5:
            targets.append(fields[4])
    return targets


class FixtureServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, files):
        super().__init__(("127.0.0.1", 443), FixtureHandler)
        self.files = files
        self.mode = "good"
        self.requests = []


class FixtureHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if not self.path.startswith(RELEASE_PREFIX):
            self.send_error(404)
            return
        name = self.path[len(RELEASE_PREFIX):]
        if name not in self.server.files:
            self.send_error(404)
            return
        path = self.server.files[name]
        mode = self.server.mode
        self.server.requests.append({"mode": mode, "file": name})
        if mode == "download_503":
            self.send_error(503)
            return
        mutation = None
        if mode == "slh_truncated" and name == f"{SUMS}.slhdsa-shake-256s.sig":
            mutation = path.read_bytes()[:-1]
        elif mode == "mldsa_corrupt" and name == f"{SUMS}.mldsa87.sig":
            data = path.read_bytes()
            mutation = bytes([data[0] ^ 1]) + data[1:]
        append = mode == "archive_corrupt" and name == BLOCK_ARCHIVE
        length = len(mutation) if mutation is not None else path.stat().st_size + int(append)
        self.send_response(200)
        self.send_header("Content-Length", str(length))
        self.end_headers()
        try:
            if mutation is not None:
                self.wfile.write(mutation)
            else:
                with path.open("rb") as stream:
                    shutil.copyfileobj(stream, self.wfile, 1024 * 1024)
                if append:
                    self.wfile.write(b"X")
        except (BrokenPipeError, ConnectionResetError):
            pass


def prepare_fixtures(output, archive, archive_sha256):
    fixture = output / "fixtures"
    keys = fixture / "private-keys"
    served = fixture / "block"
    for directory in (keys, served):
        directory.mkdir(parents=True, mode=0o700)
    shutil.copyfile(archive, served / BLOCK_ARCHIVE)
    if sha(served / BLOCK_ARCHIVE) != archive_sha256:
        raise SystemExit("copied Gateway archive hash mismatch")
    (served / SUMS).write_text(f"{sha(served / BLOCK_ARCHIVE, 'sha384')}  {BLOCK_ARCHIVE}\n")
    for scheme, algorithm in SCHEMES.items():
        key = keys / f"{scheme}.key"
        run(["openssl", "genpkey", "-algorithm", algorithm, "-out", key])
        run(["openssl", "pkey", "-in", key, "-pubout", "-out", fixture / f"{scheme}.pub"])
        run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", served / SUMS,
             "-out", served / f"{SUMS}.{scheme}.sig"])
    run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-noenc", "-days", "2",
         "-subj", "/CN=BlockPost installer fixture CA", "-addext", "basicConstraints=critical,CA:TRUE",
         "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-keyout", keys / "ca.key",
         "-out", fixture / "ca.pem"])
    run(["openssl", "req", "-new", "-newkey", "rsa:2048", "-noenc", "-subj", "/CN=github.com",
         "-keyout", keys / "https.key", "-out", fixture / "https.csr"])
    (fixture / "https.ext").write_text(
        "subjectAltName=DNS:github.com\nbasicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n")
    run(["openssl", "x509", "-req", "-in", fixture / "https.csr", "-CA", fixture / "ca.pem",
         "-CAkey", keys / "ca.key", "-CAcreateserial", "-days", "2",
         "-extfile", fixture / "https.ext", "-out", fixture / "https.pem"])
    for key in keys.iterdir():
        key.chmod(0o600)
    return fixture, served


def write_minimal_etc(child):
    etc = child / "etc"
    etc.mkdir(mode=0o755)
    (etc / "passwd").write_text(
        "root:x:0:0:root:/root:/bin/sh\n"
        "nobody:x:65534:65534:nobody:/:/usr/sbin/nologin\n")
    (etc / "group").write_text("root:x:0:\nnobody:x:65534:\n")
    (etc / "shadow").write_text("root:*:0:0:99999:7:::\nnobody:*:0:0:99999:7:::\n")
    (etc / "gshadow").write_text("root:*::\nnobody:*::\n")
    (etc / "nsswitch.conf").write_text(
        "passwd: files\ngroup: files\nshadow: files\nhosts: files dns\n")
    (etc / "hosts").write_text("127.0.0.1 localhost\n::1 localhost\n127.0.0.1 github.com\n")
    (etc / "resolv.conf").write_text("# github.com is resolved only from this chroot hosts file\n")
    (etc / "login.defs").write_text(
        "UID_MIN 1000\nUID_MAX 60000\nGID_MIN 1000\nGID_MAX 60000\n"
        "SYS_UID_MIN 201\nSYS_UID_MAX 999\nSYS_GID_MIN 201\nSYS_GID_MAX 999\n"
        "CREATE_HOME no\nUSERGROUPS_ENAB yes\nENCRYPT_METHOD SHA512\nUMASK 077\n")
    default = etc / "default"
    default.mkdir()
    (default / "useradd").write_text(
        "GROUP=100\nHOME=/home\nINACTIVE=-1\nEXPIRE=\nSHELL=/bin/bash\n"
        "SKEL=/etc/skel\nCREATE_MAIL_SPOOL=no\n")
    (etc / "skel").mkdir()
    systemd = etc / "systemd/system"
    systemd.mkdir(parents=True)
    for path in (etc, default, etc / "skel", etc / "systemd", systemd):
        os.chown(path, 0, 0)
        path.chmod(0o755)
    for path in (etc / "passwd", etc / "group", etc / "nsswitch.conf", etc / "hosts",
                 etc / "resolv.conf", etc / "login.defs", default / "useradd"):
        os.chown(path, 0, 0)
        path.chmod(0o644)
    for path in (etc / "shadow", etc / "gshadow"):
        os.chown(path, 0, 0)
        path.chmod(0o000)


def make_device(path, major, minor):
    os.mknod(path, 0o666 | stat_ifchr(), os.makedev(major, minor))
    os.chown(path, 0, 0)
    path.chmod(0o666)


def stat_ifchr():
    import stat
    return stat.S_IFCHR


def bind_readonly(source, target, mounts):
    target.mkdir(parents=True, exist_ok=True)
    run(["mount", "--bind", source, target])
    mounts.append(target)
    run(["mount", "-o", "remount,ro,bind", target])


def prepare_child(output, name, source, fixture, mounts):
    child = output / name
    if child.exists():
        raise SystemExit(f"refusing preexisting chroot path: {child}")
    child.mkdir(mode=0o755)
    child.chmod(0o755)
    for directory in ("usr", "opt", "opt/blockpost-dotnet", "opt/blockpost-dotnet/10.0.16",
                      "run", "proc", "dev", "tmp", "root", "fixture"):
        (child / directory).mkdir(parents=True, exist_ok=True)
    (child / "bin").symlink_to("usr/bin")
    (child / "sbin").symlink_to("usr/sbin")
    (child / "lib").symlink_to("usr/lib")
    (child / "lib64").symlink_to("usr/lib64")
    write_minimal_etc(child)
    for directory in (child / "opt", child / "opt/blockpost-dotnet", child / "run",
                      child / "root", child / "fixture"):
        os.chown(directory, 0, 0)
        directory.chmod(0o755)
    (child / "tmp").chmod(0o1777)
    (child / "dev").chmod(0o755)
    make_device(child / "dev/null", 1, 3)
    make_device(child / "dev/zero", 1, 5)
    make_device(child / "dev/random", 1, 8)
    make_device(child / "dev/urandom", 1, 9)
    bind_readonly("/usr", child / "usr", mounts)
    bind_readonly(RUNTIME_PREFIX, child / "opt/blockpost-dotnet/10.0.16", mounts)
    run(["mount", "-t", "proc", "proc", child / "proc"])
    mounts.append(child / "proc")
    trusted = child / "fixture"
    (trusted / "tools").mkdir()
    (trusted / "release-keys").mkdir()
    for relative in CANDIDATE_HASHES:
        destination = trusted / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, destination)
        if sha(destination) != CANDIDATE_HASHES[relative]:
            raise SystemExit(f"copied candidate bytes changed: {relative}")
    for scheme in SCHEMES:
        shutil.copyfile(fixture / f"{scheme}.pub", trusted / "release-keys" / f"{scheme}.pub")
        production = source / "release-keys" / f"{scheme}.pub"
        if production.is_file() and sha(trusted / "release-keys" / f"{scheme}.pub") == sha(production):
            raise SystemExit("fixture public key unexpectedly matches checkout key")
    shutil.copyfile(fixture / "ca.pem", trusted / "ca.pem")
    (trusted / "ca.pem").chmod(0o644)
    return child


def assert_fresh(child):
    for name in ("opt/blockpost-gateway", "etc/blockpost-gateway",
                 "etc/systemd/system/blockpost-gateway.service",
                 "etc/systemd/system/blockpost-gateway-init.service"):
        path = child / name
        if path.exists() or path.is_symlink():
            raise AssertionError(f"unexpected leftover path: {name}")
    if list((child / "opt").glob(".blockpost-install.*")):
        raise AssertionError("installer staging directory remained")
    if any(line.startswith("blockpost-gateway:") for line in (child / "etc/passwd").read_text().splitlines()):
        raise AssertionError("service account remained after failed install")


def invoke(child, output, name, server, *, expected, error=None, extra_args=()):
    start = len(server.requests)
    started = time.monotonic()
    command = ["chroot", str(child), "/bin/sh", "/fixture/install.sh", BLOCKPOST_VERSION, *extra_args]
    process = subprocess.run(command, env=child_environment(), capture_output=True,
                             text=True, timeout=1800)
    log = output / f"{name}.log"
    log.write_text(process.stdout + "\n" + process.stderr)
    if (process.returncode == 0) != expected:
        raise AssertionError(f"{name}: unexpected exit {process.returncode}; see {log}")
    if error and error not in process.stderr:
        raise AssertionError(f"{name}: missing expected diagnostic; see {log}")
    return {"exitCode": process.returncode, "seconds": round(time.monotonic() - started, 2),
            "logSha256": sha(log), "requests": server.requests[start:]}


def archive_member_sha(archive, suffix):
    with tarfile.open(archive, "r:gz") as package:
        matches = [member for member in package.getmembers()
                   if member.isfile() and member.name.replace("\\", "/").endswith(suffix)]
        if len(matches) != 1:
            raise AssertionError(f"archive must contain exactly one {suffix}")
        extracted = package.extractfile(matches[0])
        return hashlib.sha256(extracted.read()).hexdigest()


def verify_installed(child, archive):
    host = str(RUNTIME_HOST)
    root = str(RUNTIME_PREFIX)
    for unit, expected in (("blockpost-gateway.service", "serve"),
                           ("blockpost-gateway-init.service", "init")):
        text = (child / "etc/systemd/system" / unit).read_text()
        if f"ExecStart={host} /opt/blockpost-gateway/BlockPost.Gateway.dll {expected}" not in text.splitlines():
            raise AssertionError(f"{unit} is not bound to the canonical manual host")
        if f"Environment=DOTNET_ROOT={root}" not in text.splitlines():
            raise AssertionError(f"{unit} is missing DOTNET_ROOT for the manual prefix")
        if "ExecStart=/usr/bin/dotnet " in text:
            raise AssertionError(f"{unit} still references the vendor host")
    uid = run(["chroot", child, "id", "-u", "blockpost-gateway"], env=child_environment())
    gid = run(["chroot", child, "id", "-g", "blockpost-gateway"], env=child_environment())
    version = run(["chroot", f"--userspec={uid}:{gid}", child,
                   "/usr/bin/env", f"DOTNET_ROOT={root}", "DOTNET_MULTILEVEL_LOOKUP=0",
                   host, "/opt/blockpost-gateway/BlockPost.Gateway.dll", "--version"],
                  env=child_environment())
    if version != BLOCKPOST_VERSION:
        raise AssertionError(f"Gateway --version under service account returned {version!r}")
    sqlite = child / "opt/blockpost-gateway/libsqlite3.so.0"
    expected_sqlite = archive_member_sha(archive, "app/libsqlite3.so.0")
    if sha(sqlite) != expected_sqlite:
        raise AssertionError("installed SQLite bytes differ from the accepted archive")
    configuration = json.loads((child / "etc/blockpost-gateway/exchange.json").read_text())
    if configuration.get("sqliteLibrary") != "/opt/blockpost-gateway/libsqlite3.so.0":
        raise AssertionError("exchange.json does not use the bundled SQLite path")
    trust = child / "etc/blockpost-gateway/trust.json"
    if trust.stat().st_mode & 0o777 != 0o400:
        raise AssertionError("trust.json mode is not 0400")
    if run(["chroot", child, "id", "-u", "blockpost-gateway"], env=child_environment()) == "0":
        raise AssertionError("service account must not be root")
    return {
        "gatewayVersion": version,
        "sqliteSha256": expected_sqlite,
        "units": file_inventory(child / "etc/systemd/system"),
        "application": file_inventory(child / "opt/blockpost-gateway"),
        "configuration": file_inventory(child / "etc/blockpost-gateway"),
    }


def clean_source_revision(source):
    # Чистый Git HEAD: 40 строчных hex и пустой tracked/untracked status.
    def git(*arguments):
        return subprocess.check_output(
            ("git", "--no-optional-locks", *arguments), cwd=source, text=True,
            env=host_environment()).strip()

    revision = git("rev-parse", "--verify", "HEAD")
    status = git("status", "--porcelain", "--untracked-files=normal")
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or status:
        raise SystemExit("source checkout must be a clean Git tree at a 40-character lowercase hex HEAD")
    return revision


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{64}", arguments.archive_sha256):
        raise SystemExit("--archive-sha256 must be 64 lowercase hex characters")
    return arguments


def preflight(arguments):
    if os.geteuid() != 0 or platform.system() != "Linux" or platform.machine() != "ppc64le":
        raise SystemExit("run as root on Linux ppc64le")
    release = parse_os_release(Path("/etc/os-release"))
    if release.get("ID") != "almalinux" or release.get("VERSION_ID") != "10.3":
        raise SystemExit("this full installer check runs only on AlmaLinux 10.3")
    source = require_absolute_existing(arguments.source, "--source", directory=True)
    archive = require_absolute_existing(arguments.archive, "--archive")
    source_revision = clean_source_revision(source)
    runtime = arguments.runtime
    output = arguments.output
    if not runtime.is_absolute() or runtime != RUNTIME_PREFIX:
        raise SystemExit("--runtime must be exactly /opt/blockpost-dotnet/10.0.16")
    if not output.is_absolute():
        raise SystemExit("--output must be an absolute path")
    if output.exists() or output.is_symlink():
        raise SystemExit("--output must be a new private directory")
    if not output.parent.is_dir():
        raise SystemExit("--output parent directory does not exist")
    if str(output) in SYSTEM_GUARD or any(str(output).startswith(path + "/") for path in ("/usr", "/etc", "/proc", "/sys", "/dev")):
        raise SystemExit("--output must not replace a live system path")
    if output == RUNTIME_PREFIX or RUNTIME_PREFIX in output.parents or output in RUNTIME_PREFIX.parents:
        raise SystemExit("--output must not overlap the manual runtime prefix")
    require_root_safe_directory(output.parent)
    require_root_safe_directory(RUNTIME_PREFIX)
    require_root_safe_directory(Path("/opt/blockpost-dotnet"))
    if not RUNTIME_HOST.is_file():
        raise SystemExit("manual runtime host is missing")
    for relative, digest in CANDIDATE_HASHES.items():
        path = source / relative
        if not path.is_file() or sha(path) != digest:
            raise SystemExit(f"candidate hash mismatch: {relative}")
    if sha(archive) != arguments.archive_sha256:
        raise SystemExit("Gateway archive SHA-256 does not match --archive-sha256")
    for path, digest in VENDOR_HASHES.items():
        if not path.is_file() or sha(path) != digest:
            raise SystemExit(f"vendor runtime is not the known-bad AlmaLinux payload: {path}")
    if sha(VENDOR_CORECLR) == json.loads((source / "tools/ppc64le-dotnet-runtime.json").read_text())["nativePayloadSha256"]["libcoreclr.so"]:
        raise SystemExit("vendor libcoreclr.so unexpectedly matches the accepted runtime")
    if shutil.disk_usage(output.parent).free < 2 * 1024**3:
        raise SystemExit("need at least 2 GiB free space for disposable fixtures")
    if port_in_use("127.0.0.1", 443):
        raise SystemExit("127.0.0.1:443 is already in use")
    if any(target == str(output) or target.startswith(str(output) + "/") for target in mounted_targets()):
        raise SystemExit("refusing preexisting mounts under --output")
    helper = source / "tools/check-ppc64le-dotnet.py"
    vendor = subprocess.run(["python3", "-I", "-B", str(helper), "--dotnet", str(VENDOR_HOST if VENDOR_HOST.exists() else VENDOR_DOTNET)],
                            env=host_environment(), capture_output=True, text=True, timeout=180)
    if vendor.returncode == 0:
        raise SystemExit("vendor runtime was accepted; refusing to continue")
    accepted = subprocess.run(["python3", "-I", "-B", str(helper), "--dotnet", str(RUNTIME_HOST)],
                              env=host_environment(), capture_output=True, text=True, timeout=180)
    if accepted.returncode != 0 or accepted.stdout.splitlines() != [str(RUNTIME_HOST), str(RUNTIME_PREFIX)]:
        raise SystemExit("manual runtime prefix failed the candidate checker:\n" + accepted.stderr)
    return source, archive, output, source_revision


def main():
    arguments = parse_arguments()
    source, archive, output, source_revision = preflight(arguments)
    os.umask(0o077)
    output.mkdir(mode=0o700)
    REPORT["candidateHashes"] = {relative: sha(source / relative) for relative in CANDIDATE_HASHES}
    REPORT["sourceRevision"] = source_revision
    REPORT["archiveSha256"] = sha(archive)
    REPORT["runtimePrefix"] = str(RUNTIME_PREFIX)
    REPORT["runtimeTreeSha256Before"] = tree_digest(RUNTIME_PREFIX)
    REPORT["vendorHashesBefore"] = {str(path): sha(path) for path in VENDOR_HASHES}
    save_report(output)
    fixture, served = prepare_fixtures(output, archive, arguments.archive_sha256)
    files = {path.name: path for path in served.iterdir()}
    server = FixtureServer(files)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(fixture / "https.pem", fixture / "private-keys/https.key")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    mounts = []
    runtime_before = REPORT["runtimeTreeSha256Before"]
    vendor_before = REPORT["vendorHashesBefore"]
    try:
        def fresh_child(name):
            child = prepare_child(output, name, source, fixture, mounts)
            assert_fresh(child)
            return child

        def unchanged_runtime():
            if tree_digest(RUNTIME_PREFIX) != runtime_before:
                raise AssertionError("manual runtime prefix bytes changed")
            if {str(path): sha(path) for path in VENDOR_HASHES} != vendor_before:
                raise AssertionError("vendor runtime bytes changed")

        server.mode = "good"
        child = fresh_child("missing-dotnet")
        result = invoke(child, output, "missing-dotnet", server, expected=False,
                        error="PowerPC 64 LE requires --dotnet")
        if result["requests"]:
            raise AssertionError("missing --dotnet reached the network")
        assert_fresh(child)
        unchanged_runtime()
        passed(output, "Missing --dotnet rejected before downloads or writes", **result)

        child = fresh_child("vendor-runtime")
        vendor_arg = str(VENDOR_HOST if (child / "usr/bin/dotnet").exists() else VENDOR_DOTNET)
        result = invoke(child, output, "vendor-runtime", server, expected=False,
                        error="cannot use the provided PowerPC .NET runtime",
                        extra_args=("--dotnet", vendor_arg))
        if result["requests"]:
            raise AssertionError("vendor runtime reached the network")
        assert_fresh(child)
        unchanged_runtime()
        passed(output, "Known-bad vendor runtime rejected before downloads or writes",
               vendorArgument=vendor_arg, **result)

        failures = [
            ("slh_truncated", "missing or invalid SHA384SUMS signature: slhdsa-shake-256s"),
            ("mldsa_corrupt", "SHA384SUMS signature verification failed: mldsa87"),
            ("archive_corrupt", "release checksum mismatch"),
            ("download_503", "cannot download signed release file"),
        ]
        for mode, error in failures:
            server.mode = mode
            child = fresh_child(mode)
            result = invoke(child, output, mode, server, expected=False, error=error,
                            extra_args=("--dotnet", str(RUNTIME_HOST)))
            if not result["requests"]:
                raise AssertionError(f"{mode}: expected HTTPS requests after runtime acceptance")
            assert_fresh(child)
            unchanged_runtime()
            passed(output, mode + ": no application/account/unit/staging writes", **result)

        server.mode = "good"
        child = fresh_child("valid-install")
        result = invoke(child, output, "valid-install", server, expected=True,
                        extra_args=("--dotnet", str(RUNTIME_HOST)))
        installed = verify_installed(child, archive)
        unchanged_runtime()
        passed(output, "Valid install binds both units to the manual host and keeps archive SQLite",
               **result, installed=installed)

        preserved = {
            "application": file_inventory(child / "opt/blockpost-gateway"),
            "configuration": file_inventory(child / "etc/blockpost-gateway"),
            "units": {
                name: file_inventory(child / "etc/systemd/system")[name]
                for name in ("blockpost-gateway.service", "blockpost-gateway-init.service")
            },
        }
        server.mode = "download_503"
        result = invoke(child, output, "existing-installation-refused", server, expected=False,
                        error="existing installation files at",
                        extra_args=("--dotnet", str(RUNTIME_HOST)))
        if result["requests"]:
            raise AssertionError("reinstall reached the network")
        after = {
            "application": file_inventory(child / "opt/blockpost-gateway"),
            "configuration": file_inventory(child / "etc/blockpost-gateway"),
            "units": {
                name: file_inventory(child / "etc/systemd/system")[name]
                for name in ("blockpost-gateway.service", "blockpost-gateway-init.service")
            },
        }
        if after != preserved:
            raise AssertionError("reinstall attempt changed installed files")
        unchanged_runtime()
        passed(output, "Reinstall rejected before network with installed files preserved", **result)

        for relative, digest in CANDIDATE_HASHES.items():
            if sha(source / relative) != digest:
                raise AssertionError(f"source candidate changed during the test: {relative}")
        try:
            if clean_source_revision(source) != source_revision:
                raise AssertionError("source revision changed during the test")
        except SystemExit as error:
            raise AssertionError(str(error)) from None
        REPORT["runtimeTreeSha256After"] = tree_digest(RUNTIME_PREFIX)
        REPORT["vendorHashesAfter"] = {str(path): sha(path) for path in VENDOR_HASHES}
        REPORT["status"] = "FULL_INSTALLER_FIXTURE_CHECKS_PASSED_TRANSPORT_ACCEPTANCE_PENDING"
        REPORT["fixtureKeyWarning"] = "Disposable keys; no production signing or public Gateway publication performed"
        REPORT["servicesStarted"] = False
        save_report(output)
        print(REPORT["status"], flush=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)
        umount_errors = []
        for mount in reversed(mounts):
            try:
                run(["umount", mount])
            except Exception as error:
                umount_errors.append(f"{mount}: {error}")
        if umount_errors:
            REPORT["umountErrors"] = umount_errors
            if output.exists():
                save_report(output)
            raise SystemExit("failed to unmount disposable chroot paths: " + "; ".join(umount_errors))


if __name__ == "__main__":
    output_path = None
    try:
        parsed = parse_arguments()
        output_path = parsed.output
        main()
    except Exception:
        if output_path is not None and output_path.exists():
            REPORT["status"] = "FAILED"
            REPORT["error"] = traceback.format_exc()
            save_report(output_path)
        raise
