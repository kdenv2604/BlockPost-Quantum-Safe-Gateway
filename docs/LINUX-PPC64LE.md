# Linux PowerPC 64 little endian

Initial Gateway 4.0.0 work targeted stable AlmaLinux 10.3 `ppc64le` under QEMU
POWER9 emulation. Release acceptance for 4.0.1 requires execution in that guest,
including native CTest and the installer and interoperability checks below.
The 4.0.1 Gateway and 10.0.16 runtime archives carry the `-QEMU` suffix.
Testing on IBM POWER hardware is pending.

Gateway needs stable .NET and ASP.NET Core 10.0 frameworks. Preview releases
and patches older than 10.0.16 do not satisfy that requirement. Current
PowerPC acceptance covers only the published fixed community runtime 10.0.16.
A higher unvalidated 10.0 patch is not accepted merely because its version
number is larger.

AlmaLinux 10.3's signed vendor .NET 10.0.16 packages contain the known-bad
Mono runtime. Do not use that vendor runtime for Gateway, and do not overwrite
the distribution-owned `/usr/bin/dotnet` host or alter AlmaLinux .NET packages.
The corrected runtime is installed manually into a separate system prefix.
The installer only checks the provided `--dotnet` path and then uses that
validated host in the Gateway and init services. It does not download, copy,
register or replace a PowerPC runtime.

The accepted runtime is published at
[linux-ppc64le-10.0.16](https://github.com/kdenv2604/runtime/releases/tag/linux-ppc64le-10.0.16).
The complete ASP.NET Core archive is
`aspnetcore-runtime-10.0.16-linux-ppc64le-QEMU.tar.gz` with SHA-256
`aed41a172bbd1f781af360d0fb3cedc74487db989bfaf9c282b7339c0fb40c58`.
That archive contains the host, `hostfxr` 10.0.16, both 10.0.16 frameworks
and the accepted native payload. The matching
`dotnet-runtime-10.0.16-linux-ppc64le-QEMU.tar.gz` archive has SHA-256
`671de0f15cc7622766712737e1b27c9e238ad4d253150ae0dc37e2416e317480`.
The published launcher can report the stable host package version 11.0.1;
that launcher version is not the selected framework or `hostfxr` version.
`tools/ppc64le-dotnet-runtime.json` records the accepted framework version,
native file version `10.0.1626.62801`, native source revision
`72a8a42daf48641706d57a83cb7c1b6f5e2eb8fe` and the complete native payload
hashes.

## Manual runtime installation

Use a trusted local checkout with both public keys in `release-keys/`.
Download `SHA384SUMS`, `SHA384SUMS.slhdsa-shake-256s.sig`,
`SHA384SUMS.mldsa87.sig` and the ASP.NET Core archive from the fixed runtime
release. Verify both signatures with the same trusted BlockPost public keys
used for Gateway releases, then check the archive digest from the signed
manifest and the pinned SHA-256 above. Do not use an unversioned `latest`
download.

Extract the verified ASP.NET Core archive into a fresh shared prefix. The
path `/opt/blockpost-dotnet/10.0.16` is an operator example; the installer
does not create that directory or install the runtime:

```sh
sudo mkdir -p /opt/blockpost-dotnet
sudo mkdir -m 0755 /opt/blockpost-dotnet/10.0.16
sudo tar -xzf aspnetcore-runtime-10.0.16-linux-ppc64le-QEMU.tar.gz \
  -C /opt/blockpost-dotnet/10.0.16 --no-same-owner --no-same-permissions
sudo chown -R root:root /opt/blockpost-dotnet/10.0.16
sudo chmod -R a+rX,go-w /opt/blockpost-dotnet/10.0.16
```

The selected prefix, host and native files must be owned by root, readable
and executable by the future `blockpost-gateway` service account, and not
writable by unprivileged users. Trusted root-owned symbolic links are
accepted only when the resolved host can be represented safely in the
shell and systemd units.

Confirm the selected host, not `/usr/bin/dotnet` and not `dotnet --version`:

```sh
sudo /opt/blockpost-dotnet/10.0.16/dotnet --list-runtimes
```

The listing must include `Microsoft.NETCore.App 10.0.16` and
`Microsoft.AspNetCore.App 10.0.16` from that prefix. The directory
`host/fxr/10.0.16/libhostfxr.so` must exist even when the launcher package
is 11.0.1.

## Gateway installation

Install the signed Gateway 4.0.1 archive with the validated host path.

```sh
sudo sh install.sh 4.0.1 --dotnet /opt/blockpost-dotnet/10.0.16/dotnet
```

`--dotnet` is required on PowerPC 64 LE and is rejected on other
architectures. The installer validates the real executable and prefix
before the installer lock, any download, or writing Gateway files:
architecture, ownership, permissions, both stable 10.0.16 frameworks,
`hostfxr` 10.0.16, the accepted native source and file version, and every
native payload hash. Missing, wrong-architecture, incompatible or unfixed
vendor runtimes are rejected with the public fixed-runtime link. After the
signed Gateway archive is verified, the installer starts that exact
application with `--version` on the selected host, then writes both systemd
`ExecStart` lines to the validated host. Debian 13 RISC-V 64 keeps its
automatic runtime installation; x64 and ARM64 keep the existing system
`/usr/bin/dotnet` behavior.

The architecture-specific archive contains the native `BlockPost.Quic` helper
under `app/quic/linux-ppc64le/` and checked SQLite 3.55.0 in
`app/libsqlite3.so.0`. The installer uses this bundled library. It expects an
existing manually installed fixed runtime on PowerPC; automatic
community-runtime installation remains specific to Debian 13 RISC-V 64.

The platform-neutral managed application is published with the official
.NET SDK 10.0.405 or later, version 4.0.1 and `UseAppHost=false`. Native
OpenSSL, the helper and SQLite are built inside the PowerPC guest. The SDK
minimum, runtime minimum, signature checks and protocol checks remain enabled.

Use the pinned signed OpenSSL 4.1.1 source with official Configure target
`linux-ppc64le`, preserving the existing static-build configuration. Run the
complete native CTest suite and retain its JUnit report. Build the native components with:

```sh
bash checks/gateway-quickstart/build-ppc64le-native.sh /path/to/new-native-output
```

This recipe downloads the locked source inputs over HTTPS, verifies their
existing signature and hash, uses one build worker and retains the complete
native work tree for diagnosis. It does not publish a release. To check the
default helper selection in a real PowerPC process, build
`checks/GatewayHelperProbe` with the same supported SDK and run its DLL with
the tested Gateway DLL as its single argument. The resulting architecture
must be `Ppc64le` and the helper path must end in
`quic/linux-ppc64le/BlockPost.Quic`. The pre-port baseline must reject that
architecture; retain both results.

Package the accepted native and managed outputs with:

```sh
python3 -I -B checks/gateway-quickstart/package.py \
  4.0.1 /path/to/build /path/to/new-output --platform linux-ppc64le
```

The build tree must contain `unix-app`, `quic/linux-ppc64le` with its exact
verification JSON and CTest XML, and `sqlite/linux-ppc64le/libsqlite3.so.0`.
Packaging requires a clean checkout, matching source revisions, ELF64
little-endian PowerPC binaries, the tested SQLite hash and source hash, and all
required native tests. Retain the source revision, compiler and SDK identities,
RPM inventory, input checksums, license files and build/test logs.

Before signing, test default helper discovery in an actual PowerPC process,
Gateway initialization, TCP, WSS and QUIC, authenticated peer learning and
approval, payload transfer and EOF handling. Report emulator-only coverage
explicitly. Do not publish an unsigned or incompletely checked candidate.


## Runtime prefix permissions and reproducible acceptance

Before executing the selected host, the checker inspects the entire physical
runtime prefix. Every directory and file must be owned by root, readable or
searchable by the service account, and protected from group/other writes.
Internal symbolic links and special files are rejected. A trusted root-owned
external alias to the host is resolved before this inspection. The published
archive contains physical directories and regular files and satisfies this
policy. Create a fresh version directory; the commands above deliberately
refuse to overwrite an existing `10.0.16` directory.

The focused unit checks use synthetic files and never execute their contents:

```sh
sudo python3 -I -B checks/gateway-quickstart/test-ppc64le-dotnet.py
```

Run the full installation check only inside a disposable AlmaLinux 10.3
PowerPC guest. The selected source must be a clean Git checkout. Obtain the
expected archive SHA-256 from the clean-build packer's `verification.json`;
do not edit a checksum into the test source. For example:

```sh
sudo python3 -I -B checks/gateway-quickstart/check-full-ppc64le-installer.py \
  --source /absolute/path/to/clean-checkout \
  --archive /absolute/path/to/BlockPost-Quantum-Safe-Gateway-4.0.1-linux-ppc64le-QEMU.tar.gz \
  --archive-sha256 EXPECTED_SHA256_FROM_PACKER_RECEIPT \
  --runtime /opt/blockpost-dotnet/10.0.16 \
  --output /opt/blockpost-installer-qa-new
```

The fixture binds its HTTPS server to loopback and uses disposable signing
keys and CA trust only in its private chroots. The original system `/usr`
and the manually prepared runtime are mounted read only. The test checks
both signature failures, corrupt/download failures, fresh installation,
service-user execution, both explicit unit host paths and refusal to replace
an existing installation. It records source revision, hashes and logs and
unmounts its private trees. It does not start the installed product services.

Cross-VM acceptance additionally exercises the original mutual-learning,
approval, payload and EOF cases against an independent FreeBSD x64 peer.
The release reproduction bundle supplies the exact fixture inputs and setup
commands. The transport adapter requires `--source-revision` and `--run-id`,
checks the actual Linux helper's source line before the cases, and records
the tested identities. For QEMU guests on one host, use an isolated second
NIC link for QUIC when usernet UDP hairpin rewrites loopback traffic to the
virtual DNS address. Keep source admission at the exact peer `/32` and all
product protocol deadlines unchanged. A 60-second emulator READY allowance
belongs only to the fixture; Linux product initialization remains 30 seconds.
