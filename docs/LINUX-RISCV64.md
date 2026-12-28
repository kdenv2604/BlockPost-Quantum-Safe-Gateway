# Debian 13 RISC-V 64

BlockPost Gateway 4.0.1 uses .NET and ASP.NET Core 10.0.16 or a later stable
10.0 patch. The RISC-V archive includes the tested SQLite 3.55.0 library and
the native transport helper. Physical RISC-V hardware has not been tested;
the acceptance environment is Debian 13 under QEMU.

## First installation

Use a trusted local checkout with both public keys in `release-keys/`.
The system must be Debian 13 RISC-V 64 with systemd. Install the installer
dependencies from Debian if they are missing:

```sh
sudo apt-get update
sudo apt-get install ca-certificates curl openssl python3 util-linux \
  libc6 libgcc-s1 libgssapi-krb5-2 libicu76 libssl3t64 libstdc++6 zlib1g
sudo sh install.sh 4.0.1
```

OpenSSL 3.5 or later is required for verification. The installer refuses
unsupported RISC-V operating systems, conflicting system .NET locations,
unsafe writable directories and an existing Gateway installation.
It does not start a public listener. Continue with the route, trusted-peer,
credential and transport configuration in [DEPLOY.md](DEPLOY.md).

## Runtime source and verification

The exact community runtime is published at
[riscv64-10.0.16](https://github.com/kdenv2604/dotnet/releases/tag/riscv64-10.0.16).
`tools/riscv64-dotnet-release.json` fixes the release URL, archive name,
SHA-256, signed-manifest SHA-256 and source revision. The installer verifies
both SLH-DSA-SHAKE-256s and ML-DSA-87 signatures using the existing trusted
BlockPost keys, validates the canonical manifest, then checks the archive's
authenticated SHA-384 and pinned SHA-256. It completes all downloads and
checks before installing any runtime, Gateway files or service account.
It never uses an unversioned `latest` download.

The combined `aspnetcore-runtime-10.0.16-linux-riscv64.tar.gz` contains both
required frameworks. Its SHA-256 is
`d1556f0961a454ddffce5a06005a4f0f21659a78e7d27b73c4c6addf87674f52`.
SDKs 10.0.116 and 10.0.405, source recipes, build inputs, licenses and acceptance
evidence are available in the same release; the installer does not need an SDK.

## Existing .NET installations

On a fresh system, .NET is installed in `/usr/share/dotnet`, exposed through
`/usr/bin/dotnet` and registered in `/etc/dotnet/install_location_riscv64`.
Other applications and users can use the installation without a user-specific
`DOTNET_ROOT` setting.

For an existing system installation, the installer follows the system
`dotnet` command and existing install-location registrations. Conflicting
roots require the administrator to align these paths before continuing.
User-private installations are not changed.

If both stable 10.0 frameworks are already at patch 16 or later, the runtime
download is skipped. Otherwise the missing 10.0.16 version directories are
added alongside existing versions. A .NET 11 installation is retained and
does not satisfy the .NET 10 requirement. Existing hosts, SDKs and existing
framework directories are never overwritten. License and provenance files
for this bundle are kept under `licenses/blockpost-dotnet/10.0.16/` in the
selected root.

Before exposing a new system command, the installer checks that the original
runtime and SDK inventories are preserved and starts the downloaded Gateway
with `--version` on that host. A failed runtime installation removes only the
objects created by that attempt. Interrupted downloads leave system .NET
unchanged. Do not run another .NET installer or package-manager transaction
concurrently. This file installer is not a Debian package and is not recorded
as a package-manager-owned runtime.

## Repeating the installer checks

Run the ownership, version-selection and rollback checks on Linux as root:

```sh
sudo python3 -I -B checks/gateway-quickstart/test-riscv64-installer.py
```

These tests use explicit synthetic hosts and SDK files for the 10.0.17 and
11.0.0 preservation cases. They do not claim to execute those runtime versions.
On Debian 13 RISC-V 64, first verify the published runtime's two signatures
and checksum, then use an already verified Gateway application for the real
runtime integration check:

```sh
sudo python3 -I -B checks/gateway-quickstart/check-riscv64-runtime-install.py \
  /path/to/aspnetcore-runtime-10.0.16-linux-riscv64.tar.gz \
  /path/to/app/BlockPost.Gateway.dll --version 4.0.1
```

The real check uses an isolated system tree in `/var/tmp`, intentionally
fails an application-version probe, verifies rollback, retries the installation,
checks that a repeat leaves file hashes unchanged and checks visibility as
`nobody`. It removes its temporary tree and does not change the host's `/usr`.
Full release acceptance also requires the signed Gateway installer and the
TCP, WSS and QUIC interoperability checks with a FreeBSD x64 peer.

## Repeating the Gateway build

Use a clean checkout and keep outputs outside it. Place the published SDK
10.0.405 archive, `SHA384SUMS` and both signatures from the fixed .NET release
in one input directory. Prepare the private static OpenSSL 4.1.1 prefix using
`tools/blockpost-tls/build-openssl.py` with the signed source and pinned
`linux64-riscv64` target, as described in [DEPLOY.md](DEPLOY.md).

```sh
bash checks/gateway-quickstart/build-riscv64-release.sh \
  /path/to/signed-dotnet-release /path/to/private-openssl/install \
  /path/to/new-blockpost-build
```

The recipe checks both release signatures and the exact SDK hashes, extracts
the SDK into its own output directory, uses one worker, preserves source
cleanliness, builds Gateway 4.0.1 and the native helper, runs all native CTest
cases and builds SQLite from its pinned source. It creates package receipts
and an **unsigned candidate**. Package restore uses the project's configured
NuGet sources and a new package cache. Record the complete build log, source
revision, downloaded package cache and generated verification files. A
successful build is followed by the installer and FreeBSD interoperability
checks; it does not automatically sign or publish a release.

The shared-root layout follows Microsoft's
[distribution packaging guidance](https://learn.microsoft.com/en-us/dotnet/core/distribution-packaging)
and [manual installation guidance](https://learn.microsoft.com/en-us/dotnet/core/install/linux-scripted-manual).
