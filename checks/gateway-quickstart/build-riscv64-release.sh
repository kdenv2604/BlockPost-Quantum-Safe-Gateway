#!/bin/bash
set -euo pipefail
umask 022

fail() { printf 'BlockPost RISC-V build: %s\n' "$*" >&2; exit 1; }
[[ $# == 3 ]] || fail 'usage: build-riscv64-release.sh <signed-dotnet-release-directory> <verified-openssl-prefix> <new-output-directory>'
[[ $(uname -s) == Linux && $(uname -m) == riscv64 ]] || fail 'run on Debian 13 RISC-V 64'
(. /etc/os-release; [[ ${ID:-} == debian && ${VERSION_ID:-} == 13 ]]) || fail 'run on Debian 13 RISC-V 64'
repo=$(git -C "$(dirname -- "$(readlink -f -- "$0")")" rev-parse --show-toplevel)
release=$(readlink -f -- "$1")
openssl_prefix=$(readlink -f -- "$2")
output=$(realpath -m -- "$3")
[[ ! -e $output && ! -L $output && -d $(dirname -- "$output") ]] || fail 'output must be a new directory in an existing parent'
case "$output/" in "$repo/"*) fail 'keep all outputs outside the source checkout' ;; esac
[[ -z $(git -C "$repo" status --porcelain --untracked-files=normal) ]] || fail 'source checkout must be clean'
revision=$(git -C "$repo" rev-parse HEAD)
available=$(df -B1 --output=avail "$(dirname -- "$output")" | tail -n 1)
(( available >= 8 * 1024 * 1024 * 1024 )) || fail 'at least 8 GiB of free space is required'

. "$repo/tools/release-verification.sh"
release_require_openssl
mkdir -m 0755 "$output"
mkdir "$output/verification"
release_prepare_public_keys "$repo/release-keys" "$output/verification"
for name in SHA384SUMS SHA384SUMS.slhdsa-shake-256s.sig SHA384SUMS.mldsa87.sig; do
    cp -- "$release/$name" "$output/verification/$name"
done
(cd "$output/verification" && printf '%s  SHA384SUMS\n' \
    ba7d65a98802c1968eece1dc19ec2b051a4b454ed650e303666582fba6dbeb30 | sha256sum --strict -c -)
release_verify_signatures "$output/verification"
sdk_archive=dotnet-sdk-10.0.405-linux-riscv64.tar.gz
sdk_digest=$(release_manifest_digest "$output/verification/SHA384SUMS" "$sdk_archive")
(cd "$release" && printf '%s  %s\n' "$sdk_digest" "$sdk_archive" | sha384sum --strict -c - &&
    printf '%s  %s\n' 711d2abd733b4d3b886c1d074cf5308a7db045ad99def7dce949c488c01b1588 "$sdk_archive" | sha256sum --strict -c -)
mkdir "$output/sdk"
tar -xzf "$release/$sdk_archive" -C "$output/sdk" --no-same-owner --no-same-permissions
export DOTNET_ROOT="$output/sdk"
export PATH="$DOTNET_ROOT:$PATH"
export DOTNET_CLI_HOME="$output/cli-home"
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 DOTNET_PROCESSOR_COUNT=1
export NUGET_PACKAGES="$output/nuget"
export CMAKE_BUILD_PARALLEL_LEVEL=1
[[ $(dotnet --version) == 10.0.405 ]] || fail 'the selected SDK is not 10.0.405'
dotnet --info > "$output/verification/dotnet-info.txt"

cd "$repo"
sh -n install.sh tools/release-verification.sh
dotnet publish src/BlockPost.Gateway/BlockPost.Gateway.csproj -c Release -p:Version=4.0.1 \
    -p:BlockPostGatewayOnly=true -p:UseAppHost=false --self-contained false \
    --artifacts-path "$output/managed-artifacts" -o "$output/build/unix-app" -m:1
[[ $(dotnet "$output/build/unix-app/BlockPost.Gateway.dll" --version) == 4.0.1 ]] || fail 'incorrect Gateway version'
cmake -S tools/blockpost-tls -B "$output/native" -DCMAKE_BUILD_TYPE=Release \
    "-DBLOCKPOST_OPENSSL_PREFIX=$openssl_prefix"
cmake --build "$output/native" --parallel 1
ctest --test-dir "$output/native" --output-on-failure --output-junit "$output/native/ctest.xml"
python3 -I -B checks/gateway-quickstart/build-native.py --sqlite-only --output-dir "$output/sqlite"
mkdir -p "$output/build/quic" "$output/build/sqlite/linux-riscv64"
cp -- "$output/native/BlockPost.Quic" "$output/build/quic/linux-riscv64"
cp -- "$output/native/ctest.xml" "$output/build/quic/linux-riscv64.ctest.xml"
cp -- "$output/sqlite/libsqlite3.so.0" "$output/build/sqlite/linux-riscv64/libsqlite3.so.0"
python3 -I -B - "$repo" "$output" "$openssl_prefix" "$revision" <<'RECEIPT'
import ctypes, hashlib, json, subprocess, sys
from pathlib import Path
repo, output, prefix = map(Path, sys.argv[1:4])
revision = sys.argv[4]
def sha(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()
helper = output / 'build/quic/linux-riscv64'
sqlite = output / 'build/sqlite/linux-riscv64/libsqlite3.so.0'
lock = json.loads((repo / 'checks/gateway-quickstart/sqlite-source.json').read_text())
library = ctypes.CDLL(str(sqlite))
library.sqlite3_libversion.restype = ctypes.c_char_p
if library.sqlite3_libversion().decode('ascii') != lock['version'] or library.sqlite3_threadsafe() == 0:
    raise SystemExit('Incorrect SQLite version or mutex configuration')
receipt = {'target': 'linux-riscv64', 'sourceRevision': revision, 'helperSha256': sha(helper),
           'managedSha256': {name: sha(output / 'build/unix-app' / name) for name in ('BlockPost.dll', 'BlockPost.Gateway.dll')},
           'helperVersion': subprocess.check_output([str(helper), '--version'], text=True),
           'opensslProvenance': json.loads((prefix / 'blockpost-openssl-provenance.json').read_text()),
           'ctestSha256': sha(output / 'native/ctest.xml'),
           'sqlite': {'sha256': sha(sqlite), 'version': lock['version'], 'sourceSha3_256': lock['sha3_256']}}
helper.with_name(helper.name + '.verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
(output / 'verification/openssl-inputs-sha256.json').write_text(json.dumps(
    {str(path.relative_to(prefix)): sha(path) for path in prefix.rglob('*.a')}, indent=2) + '\n')
RECEIPT
[[ $(git rev-parse HEAD) == "$revision" && -z $(git status --porcelain --untracked-files=normal) ]] || fail 'source changed during the build'
python3 -I -B checks/gateway-quickstart/package.py 4.0.1 "$output/build" "$output/packages" --platform linux-riscv64
printf '%s\n' 'BUILD_AND_NATIVE_TESTS_COMPLETE: Gateway installer and FreeBSD TCP/WSS/QUIC acceptance are still required before signing or publication.'
