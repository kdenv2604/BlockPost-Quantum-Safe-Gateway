"""Проверка настоящего runtime в отдельном системном дереве Debian 13 RISC-V.

Архив до запуска нужно проверить по обеим подписям опубликованного списка.
Скрипт дополнительно проверяет закреплённый SHA-256 и ничего не ставит в /usr.
"""

import argparse
import importlib.util
import json
import subprocess
import tempfile
from pathlib import Path


SPEC = importlib.util.spec_from_file_location("runtime_installer", Path(__file__).resolve().parents[2]
                                              / "tools/install-riscv64-dotnet.py")
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


def files(root):
    return {str(path.relative_to(root)): INSTALLER.sha256(path) for path in root.rglob("*") if path.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("gateway", type=Path)
    parser.add_argument("--version", default="4.0.1")
    args = parser.parse_args()
    INSTALLER.require_platform()
    if INSTALLER.sha256(args.archive) != INSTALLER.RELEASE["sha256"]:
        raise SystemExit("The runtime archive does not match the pinned published SHA-256")
    with tempfile.TemporaryDirectory(prefix="blockpost-real-runtime-", dir="/var/tmp") as temporary:
        root = Path(temporary)
        root.chmod(0o755)
        prefix = root / "system"
        for directory in ("usr/bin", "usr/share", "etc"):
            (prefix / directory).mkdir(parents=True, exist_ok=True)
        layout = INSTALLER.Layout(prefix).discover()
        # Неверная ожидаемая версия вызывает настоящий отказ после распаковки
        # и запуска managed-приложения; затем тот же вход должен установиться.
        try:
            INSTALLER.install(layout, args.archive, args.gateway.resolve(strict=True), "invalid-version")
        except INSTALLER.InstallationError as error:
            if "Gateway could not start" not in str(error):
                raise
        else:
            raise RuntimeError("The negative control unexpectedly succeeded")
        if layout.root.exists() or layout.command.exists() or files(prefix):
            raise RuntimeError("A failed fresh installation left system files behind")
        INSTALLER.install(layout, args.archive, args.gateway.resolve(strict=True), args.version)
        before = files(prefix)
        INSTALLER.install(layout, None, args.gateway.resolve(strict=True), args.version)
        if before != files(prefix):
            raise RuntimeError("The second installation changed existing runtime files")
        expected = INSTALLER.run_host(layout, "--list-runtimes")
        public = subprocess.check_output(["runuser", "-u", "nobody", "--", str(layout.command), "--list-runtimes"],
                                         text=True, timeout=120).strip()
        if expected != public:
            raise RuntimeError("The system runtime is not visible to an unprivileged user")
        print(json.dumps({"status": "PASS", "archiveSha256": INSTALLER.RELEASE["sha256"],
                          "negativeLaunchRolledBack": True, "freshInstall": True, "repeatPreservedFiles": len(before),
                          "unprivilegedUser": "nobody", "runtimes": expected.splitlines()}, indent=2))


if __name__ == "__main__":
    main()
