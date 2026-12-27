# Linux PowerPC 64 little endian

The initial target is stable AlmaLinux 10.3 `ppc64le` under QEMU POWER9
emulation. Gateway remains version 4.0.0. Release acceptance requires actual
execution in that guest; a successful managed cross-build alone is insufficient.

Install the distribution's signed .NET and ASP.NET Core 10.0 runtime packages.
Both frameworks must be at least 10.0.16. Preview releases and older patches
do not satisfy Gateway's requirements. Record installed RPM versions, package
signatures and the managed file-version inventory before acceptance.

The architecture-specific archive contains the native `BlockPost.Quic` helper
under `app/quic/linux-ppc64le/` and checked SQLite 3.55.0 in
`app/libsqlite3.so.0`. The installer uses this bundled library. It expects an
existing system `/usr/bin/dotnet` on PowerPC; automatic community-runtime
installation remains specific to Debian 13 RISC-V 64.

The platform-neutral managed application is published with the official
.NET SDK 10.0.405 or later, version 4.0.0 and `UseAppHost=false`. Native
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
  4.0.0 /path/to/build /path/to/new-output --platform linux-ppc64le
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
