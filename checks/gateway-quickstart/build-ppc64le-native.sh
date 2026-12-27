#!/bin/bash
set -euo pipefail
umask 022

fail() { printf 'BlockPost PowerPC build: %s\n' "$*" >&2; exit 1; }
[[ $# == 1 ]] || fail 'usage: build-ppc64le-native.sh <new-output-directory>'
[[ $(uname -s) == Linux && $(uname -m) == ppc64le ]] || fail 'run in the Linux ppc64le guest'
repo=$(git -C "$(dirname -- "$(readlink -f -- "$0")")" rev-parse --show-toplevel)
output=$(realpath -m -- "$1")
[[ ! -e $output && ! -L $output && -d $(dirname -- "$output") ]] || fail 'output must be a new directory'
case "$output/" in "$repo/"*) fail 'keep outputs outside the source checkout' ;; esac
[[ -z $(git -C "$repo" status --porcelain --untracked-files=normal) ]] || fail 'source checkout must be clean'
revision=$(git -C "$repo" rev-parse HEAD)
available=$(df -B1 --output=avail "$(dirname -- "$output")" | tail -n 1)
(( available > 4 * 1024 * 1024 * 1024 )) || fail 'at least 4 GiB free disk space is required'
export CMAKE_BUILD_PARALLEL_LEVEL=1
mkdir -m 0755 "$output" "$output/inputs" "$output/evidence"
python3 -I -B - "$repo" "$output" <<'INPUTS'
import hashlib, json, sys, urllib.request
from pathlib import Path
repo, output = map(Path, sys.argv[1:])
lock = json.loads((repo / 'tools/blockpost-tls/openssl-source.json').read_text())
for field, name in (('source_url', 'openssl.tar.gz'), ('signature_url', 'openssl.asc'), ('public_keys_url', 'pubkeys.asc')):
    with urllib.request.urlopen(lock[field], timeout=120) as response:
        if not response.geturl().startswith('https:'):
            raise SystemExit('OpenSSL inputs require HTTPS')
        (output / 'inputs' / name).write_bytes(response.read())
manifest = {}
for path in sorted((output / 'inputs').iterdir()):
    with path.open('rb') as source:
        manifest[path.name] = hashlib.file_digest(source, 'sha256').hexdigest()
(output / 'evidence/input-sha256.json').write_text(json.dumps(manifest, indent=2) + '\n')
INPUTS
python3 -I -B "$repo/tools/blockpost-tls/build-openssl.py" \
  --archive "$output/inputs/openssl.tar.gz" --signature "$output/inputs/openssl.asc" \
  --public-keys "$output/inputs/pubkeys.asc" --target linux-ppc64le --work-dir "$output/openssl" --jobs 1
cmake -S "$repo/tools/blockpost-tls" -B "$output/native" -DCMAKE_BUILD_TYPE=Release \
  "-DBLOCKPOST_OPENSSL_PREFIX=$output/openssl/install"
cmake --build "$output/native" --parallel 1
ctest --test-dir "$output/native" --output-on-failure --output-junit "$output/evidence/ctest.xml"
python3 -I -B "$repo/checks/gateway-quickstart/build-native.py" --sqlite-only --output-dir "$output/sqlite"
"$output/native/BlockPost.Quic" --version | tee "$output/evidence/helper-version.txt"
sha256sum "$output/native/BlockPost.Quic" "$output/sqlite/libsqlite3.so.0" "$output/evidence/ctest.xml" \
  > "$output/evidence/output-sha256.txt"
[[ $(git -C "$repo" rev-parse HEAD) == "$revision" && -z $(git -C "$repo" status --porcelain --untracked-files=normal) ]] || fail 'source changed during build'
printf '%s\n' 'NATIVE_BUILD_AND_CTEST_COMPLETE_ONLY: managed/default-helper/transport/package acceptance still required.'
