#!/bin/sh
set -eu
umask 077

usage() {
    printf '%s\n' 'Usage: sh install-runtime.sh /absolute/new-prefix [--from-directory /directory/with/archives]'
}

fail() {
    printf 'BlockPost runtime installer: %s\n' "$*" >&2
    exit 1
}

if [ "$#" -eq 1 ] && [ "$1" = --help ]; then
    usage
    exit 0
fi
case "$#" in
    1) source_directory= ;;
    3)
        [ "$2" = --from-directory ] && [ -n "$3" ] || fail 'Expected --from-directory and an archive directory.'
        source_directory=$3
        ;;
    *) usage >&2; exit 1 ;;
esac

[ "$(uname -s)" = FreeBSD ] || fail 'This installer requires FreeBSD.'
architecture=$(uname -m)
if [ "$(uname -p)" = powerpc64le ]; then
    architecture=powerpc64le
fi
userland=$(freebsd-version -u)
bits=$(getconf LONG_BIT)
version=10.0.16
tag=freebsd-v10.0.16
base_url=https://github.com/kdenv2604/runtime/releases/download/$tag
aspnet=
deps=
case "$architecture:$bits:$userland" in
    i386:32:14.5-RELEASE*)
        core=dotnet-runtime-$version-freebsd-14.5-p5-i386-r3.tar.gz
        core_sha=e6247481ae409933cd8c6867b21a207edef617d2f9cba82c7e13936c37f2036f
        aspnet=aspnetcore-runtime-$version-freebsd-14-i386-r3.tar.gz
        aspnet_sha=6864870ca093201d4dd34db887744062d5ef1dd525140dd8db0165134fbdf351
        ;;
    amd64:64:15.1-RELEASE*)
        core=dotnet-and-aspnetcore-runtime-$version-freebsd-x64-r3.tar.gz
        core_sha=b84c58ac9ed0d529f01bbd05f8f81099d503a927b25e34f0b6971156b8adecb2
        ;;
    arm64:64:15.1-RELEASE*|aarch64:64:15.1-RELEASE*)
        core=dotnet-and-aspnetcore-runtime-$version-freebsd-arm64-r3.tar.gz
        core_sha=9ddf2fc8a6430ef73b1b4acdda6aa3bb04df6117522d2e69c7262d0270c9f8d6
        ;;
    powerpc64le:64:14.5-RELEASE|powerpc64le:64:14.5-RELEASE-p*)
        case "$userland" in
            *-p*)
                patch=${userland#14.5-RELEASE-p}
                case "$patch" in ''|*[!0-9]*) fail "Unsupported FreeBSD userland: $userland" ;; esac
                ;;
        esac
        core=dotnet-runtime-$version-freebsd-ppc64le-r4-QEMU.tar.gz
        core_sha=52c1310cc4004d98bf80c91303de5ad4b2ea5b5e439c9939d192f7e3b420a35e
        aspnet=aspnetcore-runtime-$version-freebsd-ppc64le-r4-QEMU.tar.gz
        aspnet_sha=6cd60f7b2996c8f3934c8cfc79a529c02483024e2326a42fe1975c45cc243815
        deps=dotnet-runtime-deps-$version-freebsd-ppc64le-r4-QEMU.tar.gz
        deps_sha=386bff6d5bb1397863a505fd6df9de320c5144d2522d77ec315062864ba11c55
        ;;
    *) fail "No verified runtime bundle for FreeBSD $userland $architecture ($bits-bit)." ;;
esac

case "$1" in /*) ;; *) fail 'Use an absolute installation prefix.' ;; esac
name=${1##*/}
case "$name" in ''|.|..) fail 'Choose a new directory as the installation prefix.' ;; esac
parent=${1%/*}
parent=$(cd -P "${parent:-/}" && pwd -P) || fail 'The parent of the installation prefix must exist.'
prefix=${parent%/}/$name
if [ -e "$prefix" ] || [ -L "$prefix" ]; then
    fail "The installation prefix already exists: $prefix"
fi

owner=$(stat -f '%u' "$parent")
mode=$(stat -f '%Lp' "$parent")
[ "$owner" = "$(id -u)" ] && [ "$((0$mode & 022))" -eq 0 ] ||
    fail 'The parent must be owned by the installer account and unwritable by group and others.'

if [ -n "$source_directory" ]; then
    case "$source_directory" in /*) ;; *) source_directory=./$source_directory ;; esac
    source_directory=$(cd -P "$source_directory" && pwd -P) || fail 'The archive directory must exist.'
else
    command -v curl >/dev/null 2>&1 || fail 'HTTPS mode requires curl. Use --from-directory with downloaded archives instead.'
fi

work=$(mktemp -d "${parent%/}/.blockpost-runtime.XXXXXXXX")
reservation=
launcher_inode=

cleanup() {
    # Remove the launcher only when it belongs to this installer invocation.
    if [ -n "$reservation" ] && [ ! -L "$prefix" ] &&
        [ "$(stat -f '%d:%i' "$prefix" 2>/dev/null || :)" = "$reservation" ]; then
        if [ -n "$launcher_inode" ] &&
            [ "$(stat -f '%d:%i' "$prefix/dotnet" 2>/dev/null || :)" = "$launcher_inode" ]; then
            rm -f "$prefix/dotnet"
        fi
        rmdir "$prefix" 2>/dev/null || :
    fi
    rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

prepare_archive() {
    archive=$1
    expected=$2
    destination=$work/$archive
    if [ -n "$source_directory" ]; then
        [ -f "$source_directory/$archive" ] || fail "Archive not found: $archive"
        cp "$source_directory/$archive" "$destination"
    else
        curl --disable --fail --silent --show-error --location --retry 2 --connect-timeout 10 --max-time 300 \
            --proto '=https' --proto-redir '=https' --output "$destination" "$base_url/$archive" ||
            fail "HTTPS download failed: $archive"
    fi
    [ "$(sha256 -q "$destination")" = "$expected" ] || fail "SHA-256 mismatch: $archive"
}

prepare_archive "$core" "$core_sha"
if [ -n "$aspnet" ]; then
    prepare_archive "$aspnet" "$aspnet_sha"
fi
if [ -n "$deps" ]; then
    prepare_archive "$deps" "$deps_sha"
fi

runtime=$work/runtime
mkdir -m 0755 "$runtime"
(
    umask 022
    tar -xf "$work/$core" -C "$runtime" --no-same-owner --no-same-permissions || exit 1
    if [ -n "$aspnet" ]; then
        tar -xf "$work/$aspnet" -C "$runtime" --no-same-owner --no-same-permissions || exit 1
    fi
    if [ -n "$deps" ]; then
        mkdir "$runtime/native-deps" || exit 1
        tar -xf "$work/$deps" -C "$runtime/native-deps" --no-same-owner --no-same-permissions || exit 1
        [ -d "$runtime/native-deps/lib" ] || exit 1
    fi
    # Архивы сохраняют права стенда. Службе нужен доступ к общему рантайму.
    chmod -R a+rX "$runtime"
) || fail 'Unable to unpack the verified runtimes.'
[ -x "$runtime/dotnet" ] || fail 'The verified archives did not install a dotnet executable.'
dotnet=$runtime/dotnet
if [ -n "$deps" ]; then
    # Keep the published PPC launcher beside runtime/ so it can resolve native libraries after a move.
    cat > "$work/dotnet" <<'LAUNCHER'
#!/bin/sh
set -eu
DOTNET_ROOT=$(CDPATH= cd "$(dirname "$0")/runtime" && pwd -P)
DOTNET_MULTILEVEL_LOOKUP=0
export DOTNET_ROOT DOTNET_MULTILEVEL_LOOKUP
if [ -d "$DOTNET_ROOT/native-deps/lib" ]; then
    LD_LIBRARY_PATH="$DOTNET_ROOT/shared/Microsoft.NETCore.App/10.0.16:$DOTNET_ROOT/native-deps/lib"
    export LD_LIBRARY_PATH
fi
exec "$DOTNET_ROOT/dotnet" "$@"
LAUNCHER
    chmod 0755 "$work/dotnet"
    dotnet=$work/dotnet
fi
runtimes=$(
    unset DOTNET_ReadyToRun COMPlus_ReadyToRun DOTNET_STARTUP_HOOKS DOTNET_ADDITIONAL_DEPS DOTNET_SHARED_STORE \
        DOTNET_ROOT_PPC64LE LD_LIBRARY_PATH LD_PRELOAD
    DOTNET_ROOT="$runtime" DOTNET_ROOT_X86="$runtime" DOTNET_ROOT_X64="$runtime" DOTNET_ROOT_ARM64="$runtime" \
        DOTNET_MULTILEVEL_LOOKUP=0 "$dotnet" --list-runtimes
) || fail 'dotnet --list-runtimes failed. Check FreeBSD ABI and runtime libraries.'
for framework in Microsoft.NETCore.App Microsoft.AspNetCore.App; do
    printf '%s\n' "$runtimes" | grep -Fxq "$framework $version [$runtime/shared/$framework]" ||
        fail "The staged installation did not report $framework $version."
done

# Claim the directory exclusively after verification. Both paths are on one filesystem.
mkdir -m 0700 "$prefix" || fail "Cannot reserve a new installation prefix: $prefix"
reservation=$(stat -f '%d:%i' "$prefix")
chmod 0755 "$prefix"
if [ -n "$deps" ]; then
    launcher_inode=$(stat -f '%d:%i' "$dotnet")
    mv "$dotnet" "$prefix/dotnet"
fi
mv "$runtime" "$prefix/runtime"
reservation=
printf 'Installed .NET and ASP.NET Core %s.\nDOTNET_ROOT=%s/runtime\n' "$version" "$prefix"
if [ -n "$deps" ]; then
    printf 'Run %s/dotnet --list-runtimes.\n' "$prefix"
fi
