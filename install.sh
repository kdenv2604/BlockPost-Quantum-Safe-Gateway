#!/bin/sh
set -eu
umask 022

fail() {
    printf 'BlockPost installer: %s\n' "$*" >&2
    exit 1
}

usage() {
    printf '%s\n' 'Usage: sudo sh install.sh <4.x.y> [--dotnet /absolute/path/to/dotnet]' \
        'Install a published, signed 4.x release on a fresh Linux system with systemd.' \
        'Use a trusted local checkout with the two public signing keys in release-keys/.' \
        'On PowerPC 64 LE, --dotnet must name the manually installed fixed .NET 10.0.16 host.'
}

version=
dotnet_path=
show_help=0
while [ "$#" -gt 0 ]; do
    case $1 in
        --help)
            show_help=1
            shift
            ;;
        --dotnet)
            [ "$#" -ge 2 ] || fail '--dotnet requires an absolute path to the dotnet host'
            [ -z "$dotnet_path" ] || fail 'specify --dotnet only once'
            dotnet_path=$2
            shift 2
            ;;
        --dotnet=*)
            [ -z "$dotnet_path" ] || fail 'specify --dotnet only once'
            dotnet_path=${1#--dotnet=}
            [ -n "$dotnet_path" ] || fail '--dotnet requires an absolute path to the dotnet host'
            shift
            ;;
        --*)
            fail "unknown installer option: $1"
            ;;
        *)
            [ -z "$version" ] || fail 'specify the exact version of a signed 4.x release'
            version=$1
            shift
            ;;
    esac
done
if [ "$show_help" -eq 1 ]; then
    usage
    exit 0
fi
[ -n "$version" ] || fail 'specify the exact version of a signed 4.x release'
case $version in
    *[!0-9.]*) fail 'expected a release version in 4.x.y format' ;;
esac
printf '%s\n' "$version" | LC_ALL=C grep -Eq '^4\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$' ||
    fail 'expected a release version in 4.x.y format'
[ "$(uname -s)" = Linux ] || fail 'this installer targets Linux'
case $(uname -m) in
    x86_64) arch=x64 ;;
    aarch64|arm64) arch=arm64 ;;
    riscv64) arch=riscv64 ;;
    ppc64le) arch=ppc64le ;;
    *) fail 'this installer supports Linux x64, ARM64, RISC-V 64 and PowerPC 64 LE' ;;
esac
case $arch in
    riscv64|ppc64le) bundled_sqlite=1 ;;
    *) bundled_sqlite=0 ;;
esac
[ "$(id -u)" -eq 0 ] || fail 'run the installer with sudo'
script_dir=$(dirname -- "$(readlink -f -- "$0")")
runtime_helper="$script_dir/tools/install-riscv64-dotnet.py"
ppc_helper="$script_dir/tools/check-ppc64le-dotnet.py"
ppc_host=
ppc_root=
runtime_required=0
if [ "$arch" = ppc64le ]; then
    # На PowerPC runtime ставится вручную; установщик только проверяет указанный путь.
    [ -n "$dotnet_path" ] || fail 'PowerPC 64 LE requires --dotnet /absolute/path/to/dotnet for the fixed .NET 10.0.16 runtime: https://github.com/kdenv2604/runtime/releases/tag/linux-ppc64le-10.0.16'
    case $dotnet_path in
        /*) ;;
        *) fail '--dotnet must be an absolute path' ;;
    esac
    command -v python3 >/dev/null 2>&1 || fail 'install python3 first'
    [ -f "$ppc_helper" ] && [ -r "$ppc_helper" ] || fail 'missing PowerPC .NET checker'
    [ -f "$script_dir/tools/ppc64le-dotnet-runtime.json" ] &&
        [ -r "$script_dir/tools/ppc64le-dotnet-runtime.json" ] ||
        fail 'missing PowerPC .NET runtime metadata'
    ppc_status=0
    ppc_info=$(python3 -I -B "$ppc_helper" --dotnet "$dotnet_path") || ppc_status=$?
    [ "$ppc_status" -eq 0 ] || fail 'cannot use the provided PowerPC .NET runtime; see the error above'
    ppc_host=$(printf '%s\n' "$ppc_info" | sed -n '1p')
    ppc_root=$(printf '%s\n' "$ppc_info" | sed -n '2p')
    [ "$(printf '%s\n' "$ppc_info" | sed -n '$=')" -eq 2 ] ||
        fail 'the PowerPC .NET checker returned an unexpected path list'
    case $ppc_host in
        */dotnet) ;;
        *) fail 'unsupported PowerPC .NET host path' ;;
    esac
    case $ppc_host in
        /*) ;;
        *) fail 'unsupported PowerPC .NET host path' ;;
    esac
    case $ppc_root in
        /*) ;;
        *) fail 'unsupported PowerPC .NET host path' ;;
    esac
    case $ppc_host$ppc_root in
        *[!a-zA-Z0-9_./-]*) fail 'unsupported PowerPC .NET host path' ;;
    esac
elif [ -n "$dotnet_path" ]; then
    fail '--dotnet is supported only on PowerPC 64 LE'
fi
if [ "$arch" = riscv64 ]; then
    [ -r /etc/os-release ] && (. /etc/os-release; [ "${ID:-}" = debian ] && [ "${VERSION_ID:-}" = 13 ]) ||
        fail 'automatic installation supports Debian 13 RISC-V 64 only'
    command -v python3 >/dev/null 2>&1 || fail 'install python3 first (Debian 13: apt-get install python3)'
    runtime_status=0
    python3 -I -B "$runtime_helper" --check || runtime_status=$?
    case $runtime_status in
        0) ;;
        3) runtime_required=1 ;;
        *) fail 'cannot use the system .NET installation; see the error above' ;;
    esac
fi
. "$script_dir/tools/release-verification.sh"
release_require_openssl

service_user=blockpost-gateway
app_dir=/opt/blockpost-gateway
config_dir=/etc/blockpost-gateway
systemd_dir=/etc/systemd/system
for dir in /opt /etc /run "$systemd_dir"; do
    [ -d "$dir" ] && [ "$(readlink -f -- "$dir")" = "$dir" ] &&
        [ "$(stat -c '%u' -- "$dir")" = 0 ] || fail "unsafe installation directory $dir"
    mode=$(stat -c '%a' -- "$dir")
    [ "$((0$mode & 022))" -eq 0 ] || fail "installation directory is writable by other users: $dir"
done
# /run/lock доступен для записи другим пользователям; корневой lock размещаем
# в защищённом /run, чтобы локальная символическая ссылка не стала целью записи.
lock=/run/blockpost-gateway-install.lock
if [ -e "$lock" ] || [ -L "$lock" ]; then
    [ -f "$lock" ] && [ ! -L "$lock" ] && [ "$(stat -c '%u' -- "$lock")" = 0 ] || fail 'unsafe installer lock'
    mode=$(stat -c '%a' -- "$lock")
    [ "$((0$mode & 022))" -eq 0 ] || fail 'installer lock is writable by other users'
fi
exec 9>"$lock"
flock -n 9 || fail 'another BlockPost installation is already running'
for path in "$app_dir" "$config_dir" "$systemd_dir/blockpost-gateway.service" "$systemd_dir/blockpost-gateway-init.service"; do
    [ ! -e "$path" ] && [ ! -L "$path" ] || fail "existing installation files at $path; use the deployment guide to upgrade"
done

if [ "$bundled_sqlite" -eq 0 ]; then
    sqlite=$(ldconfig -p | awk '$1 == "libsqlite3.so.0" && !path {path = $NF} END {print path}')
    [ -n "$sqlite" ] && [ -f "$sqlite" ] || fail 'install the SQLite shared library first'
    sqlite=$(readlink -f -- "$sqlite")
    case $sqlite in
        /*[!a-zA-Z0-9_./-]*) fail 'unsupported SQLite library path' ;;
    esac
fi

stage=$(mktemp -d -- /opt/.blockpost-install.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
trap 'exit 1' HUP INT TERM
archive="BlockPost-Quantum-Safe-Gateway-$version-linux-$arch.tar.gz"
release_url="https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/releases/download/v$version"
release_prepare_public_keys "$script_dir/release-keys" "$stage"
download_from() {
    curl --disable --fail --silent --show-error --location --retry 2 --connect-timeout 10 --max-time 1800 \
        --proto '=https' --proto-redir '=https' --output "$2/$3" "$1/$3" ||
        fail "cannot download signed release file: $3"
}
for file in SHA384SUMS SHA384SUMS.slhdsa-shake-256s.sig SHA384SUMS.mldsa87.sig; do
    download_from "$release_url" "$stage" "$file"
done
release_verify_signatures "$stage"

# The signed manifest determines which ppc64le filename release 4.0.0 uses.
qemu_archive="${archive%.tar.gz}-QEMU.tar.gz"
if [ "$arch" = ppc64le ] && [ "$version" = 4.0.0 ] &&
    digest=$(release_manifest_digest "$stage/SHA384SUMS" "$qemu_archive"); then
    archive=$qemu_archive
else
    digest=$(release_manifest_digest "$stage/SHA384SUMS" "$archive") ||
        fail 'the signed SHA384SUMS must contain exactly one entry for the requested archive'
fi
download_from "$release_url" "$stage" "$archive"
(cd "$stage" && printf '%s  %s\n' "$digest" "$archive" | sha384sum --check --strict -) ||
    fail 'release checksum mismatch'

mkdir -- "$stage/release"
tar -xzf "$stage/$archive" -C "$stage/release" --no-same-owner --no-same-permissions
release="$stage/release"
[ -z "$(find "$release" -type l -print -quit)" ] || fail 'unexpected symbolic link in release'
[ -f "$release/app/BlockPost.Gateway.dll" ] &&
    [ -x "$release/app/quic/linux-$arch/BlockPost.Quic" ] &&
    [ -f "$release/deploy/gateway/exchange.json.example" ] || fail 'release is missing gateway files'
if [ "$bundled_sqlite" -eq 1 ]; then
    # Для этих архитектур используется проверенная SQLite из подписанного архива.
    [ -f "$release/app/libsqlite3.so.0" ] || fail 'release is missing the bundled SQLite library'
    sqlite="$app_dir/libsqlite3.so.0"
fi
for unit in blockpost-gateway-init.service blockpost-gateway.service; do
    [ -f "$release/deploy/gateway/systemd/$unit" ] || fail "release is missing $unit"
done

sed -E 's#^( *"sqliteLibrary": ).*,$#\1"'"$sqlite"'",#' \
    "$release/deploy/gateway/exchange.json.example" > "$stage/exchange.json"
grep -Fq '"sqliteLibrary": "'"$sqlite"'",' "$stage/exchange.json" || fail 'release has an unexpected SQLite setting'
printf '[]\n' > "$stage/trust.json"

if [ "$arch" = riscv64 ]; then
    runtime_stage="$stage/dotnet"
    if [ "$runtime_required" -eq 1 ]; then
        runtime_info=$(python3 -I -B "$runtime_helper" --release-info) || fail 'cannot read the pinned .NET release'
        IFS=' ' read -r runtime_url runtime_archive runtime_sha256 runtime_manifest_sha256 <<EOF
$runtime_info
EOF
        mkdir -- "$runtime_stage"
        release_prepare_public_keys "$script_dir/release-keys" "$runtime_stage"
        for file in SHA384SUMS SHA384SUMS.slhdsa-shake-256s.sig SHA384SUMS.mldsa87.sig; do
            download_from "$runtime_url" "$runtime_stage" "$file"
        done
        (cd "$runtime_stage" && printf '%s  SHA384SUMS\n' "$runtime_manifest_sha256" | sha256sum --check --strict -) ||
            fail 'the .NET manifest does not match the pinned published release'
        release_verify_signatures "$runtime_stage"
        runtime_digest=$(release_manifest_digest "$runtime_stage/SHA384SUMS" "$runtime_archive") ||
            fail 'the signed .NET manifest must contain exactly one entry for the runtime archive'
        download_from "$runtime_url" "$runtime_stage" "$runtime_archive"
        (cd "$runtime_stage" && printf '%s  %s\n' "$runtime_digest" "$runtime_archive" | sha384sum --check --strict - &&
            printf '%s  %s\n' "$runtime_sha256" "$runtime_archive" | sha256sum --check --strict -) ||
            fail '.NET runtime checksum mismatch'
        python3 -I -B "$runtime_helper" --install --archive "$runtime_stage/$runtime_archive" \
            --gateway "$release/app/BlockPost.Gateway.dll" --gateway-version "$version"
    else
        python3 -I -B "$runtime_helper" --install \
            --gateway "$release/app/BlockPost.Gateway.dll" --gateway-version "$version"
    fi
fi

if [ "$arch" = ppc64le ]; then
    # До записи файлов приложения и служб проверяем запуск Gateway на выбранном host.
    ppc_status=0
    python3 -I -B "$ppc_helper" --dotnet "$ppc_host" \
        --gateway "$release/app/BlockPost.Gateway.dll" --gateway-version "$version" >/dev/null ||
        ppc_status=$?
    [ "$ppc_status" -eq 0 ] || fail 'Gateway could not start with the required version on the selected PowerPC .NET host'
    for unit in blockpost-gateway-init.service blockpost-gateway.service; do
        unit_src="$release/deploy/gateway/systemd/$unit"
        expected=serve
        [ "$unit" = blockpost-gateway-init.service ] && expected=init
        grep -Fxq "ExecStart=/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll $expected" "$unit_src" ||
            fail "release has an unexpected $unit host command"
        awk -v host="$ppc_host" -v root="$ppc_root" -v expected="$expected" '
            $0 == "ExecStart=/usr/bin/dotnet /opt/blockpost-gateway/BlockPost.Gateway.dll " expected {
                print "Environment=DOTNET_ROOT=" root
                print "Environment=DOTNET_MULTILEVEL_LOOKUP=0"
                print "ExecStart=" host " /opt/blockpost-gateway/BlockPost.Gateway.dll " expected
                rewritten = 1
                next
            }
            { print }
            END { if (!rewritten) exit 1 }
        ' "$unit_src" > "$stage/$unit" || fail "cannot configure $unit for the selected PowerPC .NET host"
        grep -Fxq "ExecStart=$ppc_host /opt/blockpost-gateway/BlockPost.Gateway.dll $expected" "$stage/$unit" ||
            fail "cannot configure $unit for the selected PowerPC .NET host"
        grep -Fxq "Environment=DOTNET_ROOT=$ppc_root" "$stage/$unit" ||
            fail "cannot configure $unit for the selected PowerPC .NET host"
    done
fi

if ! id "$service_user" >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$service_user"
fi
[ "$(id -u "$service_user")" -ne 0 ] && [ "$(id -gn "$service_user")" = "$service_user" ] ||
    fail 'the existing service account does not match the Gateway unit'

install -d -m 0750 -o root -g "$service_user" "$config_dir"
install -m 0640 -o root -g "$service_user" "$stage/exchange.json" "$config_dir/exchange.json"
install -m 0400 -o "$service_user" -g "$service_user" "$stage/trust.json" "$config_dir/trust.json"
for unit in blockpost-gateway-init.service blockpost-gateway.service; do
    if [ "$arch" = ppc64le ]; then
        install -m 0644 "$stage/$unit" "$systemd_dir/$unit"
    else
        install -m 0644 "$release/deploy/gateway/systemd/$unit" "$systemd_dir/$unit"
    fi
done
chmod 0755 "$release/app"
mv -T -- "$release/app" "$app_dir"

printf '%s\n' "BlockPost Quantum-Safe Gateway $version files installed." \
    'Configure the route and trusted peers, then initialize the vault and configure the transport before starting the service.' \
    'https://github.com/kdenv2604/BlockPost-Quantum-Safe-Gateway/blob/main/docs/DEPLOY.md'
