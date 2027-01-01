# BlockPost Gateway on Fedora

[Русский](FEDORA.md) · [English](FEDORA.en.md) · [Deutsch](FEDORA.de.md) · [Français](FEDORA.fr.md) · [Қазақша](FEDORA.kk.md) · [Татарча](FEDORA.tt.md) · [Türkçe](FEDORA.tr.md)

On 2027-01-01, the published **BlockPost 4.0.1** archives were tested on Fedora
Linux **45** Cloud Base: x64 with WHPX hardware virtualization, and ARM64 under
QEMU TCG on an x64 Windows PC. Installation, systemd initialization, the branded
HTTPS 403 page with certificate verification, and a fresh SSH connection over
TLS/TCP, WSS, and QUIC passed on both architectures. SELinux remained Enforcing.

Use the standard [Linux x64 and ARM64 archives from release 4.0.1](https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/tag/v4.0.1)
and `install.sh` from a trusted checkout of that release. Install dependencies
with the standard DNF package manager from Fedora's stable repositories.
This guide covers conventional package-based Fedora with systemd. Fedora
Atomic, Silverblue, and Kinoite were not tested. This run does not constitute
testing on physical Fedora ARM64 hardware.

## 1. Install and update dependencies

Gateway requires both the .NET and ASP.NET Core runtimes, **10.0.16 or later
in the stable 10.0 branch**, SQLite **3.54.1 or later** with mutex support,
systemd with `systemd-creds`, and OpenSSL **3.5 or later** to verify release
signatures. The archive's native helper contains its own statically linked
OpenSSL; it does not use the system library in place of that copy.

```sh
sudo dnf --refresh install aspnetcore-runtime-10.0 sqlite-libs openssl systemd \
    /usr/bin/curl tar gzip coreutils findutils gawk grep sed util-linux shadow-utils python3

sudo dnf --refresh upgrade aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl
```

The `aspnetcore-runtime-10.0` package installs both runtimes. Specifying
`/usr/bin/curl` lets DNF use an existing `curl-minimal` installation or a suitable
`curl` package.

**Do not skip the second command.** The original Fedora 45-1.4 image contained
SQLite 3.53.4, which `dnf install` left unchanged. A separate `dnf upgrade`
installed SQLite 3.54.1 from stable updates. Run this update **before** the
BlockPost installer: it records the library's resolved physical path in
`exchange.json`.

The tested environment had `aspnetcore-runtime-10.0` and `dotnet-runtime-10.0`
10.0.16-1.fc45, `sqlite-libs` 3.54.1-2.fc45, `openssl` 4.0.4-1.fc45, and
`systemd` 262-3.fc45.

Check the installed versions and SQLite availability:

```sh
/usr/bin/dotnet --list-runtimes
openssl version
systemd-creds --version
rpm -q aspnetcore-runtime-10.0 dotnet-runtime-10.0 sqlite-libs openssl systemd

python3 - <<'PY'
import ctypes
from pathlib import Path

path = Path('/usr/lib64/libsqlite3.so.0').resolve(strict=True)
library = ctypes.CDLL(str(path))
library.sqlite3_libversion.restype = ctypes.c_char_p
version = library.sqlite3_libversion().decode('ascii')
threadsafe = library.sqlite3_threadsafe()
print(f'SQLite {version}; threadsafe={threadsafe}; sqliteLibrary={path}')
if tuple(map(int, version.split('.'))) < (3, 54, 1) or not threadsafe:
    raise SystemExit('SQLite 3.54.1 or later with mutex support is required')
PY
```

The `dotnet --list-runtimes` output must include `Microsoft.NETCore.App` and
`Microsoft.AspNetCore.App` at the required 10.0.x version. The version of the
`dotnet-host` package alone does not establish that these runtimes are installed.

Fedora 44 was not tested in this run: SQLite 3.51.2 in its stable repositories
is below Gateway's minimum. These commands do not make an older library
compatible. If the system SQLite is too old, see the instructions for installing
a separate library in the [general guide (Russian)](DEPLOY.md).

## 2. Install the published archive

From the root of a trusted checkout of the release, run:

```sh
sudo sh install.sh 4.0.1
/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll --version
```

The installer selects the x64 or ARM64 archive, verifies both signatures on
`SHA384SUMS` and the archive's SHA-384 digest, creates the service account, and
installs the configuration and unit files. The expected application version
is `4.0.1`.

Check `sqliteLibrary` in `/etc/blockpost-gateway/exchange.json`: it must point
to the current physical file shown by the check above. If SQLite was updated
after installing BlockPost and the previous file was removed, update this path
with `sudoedit` before running `init` or restarting the service.

## 3. Adjust the systemd filter for Fedora's .NET build

On the tested Fedora 45 system, the original 4.0.1 init unit terminated with
`SIGSYS`: the filter blocked the .NET process's `sched_setaffinity` call.
After allowing that call on x64, the next blocked call was `sched_setscheduler`.
For the installed Fedora .NET build, add two exceptions to **both** services:

```sh
for unit in blockpost-gateway-init.service blockpost-gateway.service; do
    sudo install -d -m 0755 "/etc/systemd/system/$unit.d"
    printf '[Service]\nSystemCallFilter=sched_setaffinity sched_setscheduler\n' |
        sudo tee "/etc/systemd/system/$unit.d/10-fedora-dotnet-compat.conf" >/dev/null
    sudo chmod 0644 "/etc/systemd/system/$unit.d/10-fedora-dotnet-compat.conf"
done

sudo restorecon -RF /etc/systemd/system/blockpost-gateway-init.service.d \
    /etc/systemd/system/blockpost-gateway.service.d
sudo systemctl daemon-reload
```

This line adds two calls to the original unit's filter. Do not add an empty
`SystemCallFilter=` directive: it would reset the filter. All other restrictions,
including `NoNewPrivileges`, the empty capability set, and `RestrictRealtime`,
remain in effect. Disabling SELinux is unnecessary. Setting only
`SystemCallErrorNumber=EPERM` without these exceptions did not work in testing:
CoreCLR failed with `HRESULT 0x8007054F`.

## 4. Configure and verify the gateway

Continue with the [general deployment guide (Russian)](DEPLOY.md): configure
local TCP routes and trusted identities, prepare the encrypted vault credential,
and run `blockpost-gateway-init.service`. Then configure the direct listeners
and start the service.

For transport TLS, use a certificate and key that meet Gateway's required
profile. The private key must belong to `blockpost-gateway` and be a regular file
with mode `0400` or `0600`; group access through `0640` is unsuitable.
`trust.json` must be readable only by the service account.

```sh
sudo systemctl is-active blockpost-gateway.service
sudo journalctl -u blockpost-gateway.service -n 50 --no-pager
getenforce
```

Expect the `active` state, a `BLOCKPOST_GATEWAY_READY` log entry, and SELinux
`Enforcing`. If the service exited with `SYS`, inspect both drop-ins using
`systemctl cat blockpost-gateway-init.service blockpost-gateway.service`.

After configuration, verify the [branded HTTPS 403 page without a client certificate](DEPLOY.md#gateway-probe)
while trusting and verifying the server certificate. Open a fresh authenticated
connection to your TCP service through every enabled transport. Check QUIC
separately. For external access, allow only the configured addresses and ports
in the existing firewall: QUIC needs UDP, while WSS and TLS/TCP need TCP.

## Sources

- [Install .NET on Fedora — Microsoft](https://learn.microsoft.com/en-us/dotnet/core/install/linux-fedora).
- [ASP.NET Core Runtime 10.0 — Fedora packages](https://packages.fedoraproject.org/pkgs/dotnet10.0/aspnetcore-runtime-10.0/).
- [SQLite — Fedora packages](https://packages.fedoraproject.org/pkgs/sqlite/sqlite-libs/).
- [SystemCallFilter — systemd 262 documentation](https://www.freedesktop.org/software/systemd/man/262/systemd.exec.html).
