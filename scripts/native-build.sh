#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd -P)
python=$(command -v "${NETWORK_SIM_PYTHON:-python3}")
set --
platform=$(uname -s)
case "$platform" in
    Darwin)
        export CC=${CC:-clang} CXX=${CXX:-clang++}
        prefer_clang=yes
        export LIBXML_CFLAGS="${LIBXML_CFLAGS:--I$(xcrun --show-sdk-path)/usr/include/libxml2}"
        export LIBXML_LIBS="${LIBXML_LIBS:--lxml2}"
        library_path_env=DYLD_LIBRARY_PATH
        set -- --disable-openmp
        ;;
    Linux)
        export CC=${CC:-gcc-15} CXX=${CXX:-g++-15}
        prefer_clang=no
        library_path_env=LD_LIBRARY_PATH
        ;;
    *)
        echo "Supported native build platforms are macOS and Linux." >&2
        exit 1
        ;;
esac
export MODE=release
sources=${NETWORK_SIM_DEPS_DIR:-"$root/build/deps"}
mkdir -p "$sources"
sources=$(cd "$sources" && pwd -P)
resolve_source() (
    local override=$1 name=$2 tag=$3 url=$4
    if [[ -n $override ]]; then
        cd -- "$override" && pwd -P
        return
    fi

    local destination="$sources/$name"
    if [[ ! -e $destination ]]; then
        mkdir -p "$sources"
        local staging
        staging=$(mktemp -d "$sources/.$name.XXXXXXXX")
        trap 'rm -rf -- "$staging"' EXIT
        echo "Downloading $name at $tag" >&2
        git clone --depth 1 --branch "$tag" -- "$url" "$staging/source" || return 1
        # Publish the checkout only after cloning succeeds. A concurrent clone may win.
        "$python" - "$staging/source" "$destination" <<'PYTHON'
import os
import sys
from pathlib import Path

try:
    os.rename(sys.argv[1], sys.argv[2])
except OSError:
    if not (Path(sys.argv[2]) / ".git").is_dir():
        raise
PYTHON
    fi
    if [[ ! -d $destination/.git ]]; then
        echo "Expected a Git checkout at $destination" >&2
        return 1
    fi
    cd -- "$destination" && pwd -P
)

OMNETPP_ROOT=$(resolve_source "${OMNETPP_ROOT:-}" omnetpp omnetpp-6.1.0 https://github.com/omnetpp/omnetpp.git)
INET_ROOT=$(resolve_source "${INET_ROOT:-}" inet v4.5.4 https://github.com/inet-framework/inet.git)
SIMU5G_ROOT=$(resolve_source "${SIMU5G_ROOT:-}" simu5g v1.3.0 https://github.com/Unipisa/Simu5G.git)
export OMNETPP_ROOT INET_ROOT SIMU5G_ROOT
for pin in "$OMNETPP_ROOT:omnetpp-6.1.0" "$INET_ROOT:v4.5.4" "$SIMU5G_ROOT:v1.3.0"; do
    path=${pin%:*}
    tag=${pin##*:}
    if [[ $path == *[[:space:]]* ]]; then
        echo "Dependency paths must have no spaces. Set NETWORK_SIM_DEPS_DIR or use a checkout without spaces: $path" >&2
        exit 1
    fi
    revision=$(git -C "$path" rev-parse --verify HEAD)
    expected=$(git -C "$path" rev-parse --verify "refs/tags/$tag^{commit}")
    if [[ $revision != "$expected" ]]; then
        echo "Expected $path at $tag" >&2
        exit 1
    fi
done
cd "$OMNETPP_ROOT"
if [[ ! -f configure.user ]] || cmp -s configure.user.dist configure.user; then
    sed -e "s/^PREFER_CLANG=.*/PREFER_CLANG=$prefer_clang/" \
        -e 's/^WITH_QTENV=.*/WITH_QTENV=no/' \
        -e 's/^WITH_OSG=.*/WITH_OSG=no/' \
        -e 's/^WITH_SCAVE_PYTHON_BINDINGS=.*/WITH_SCAVE_PYTHON_BINDINGS=no/' \
        configure.user.dist > configure.user.tmp
    mv configure.user.tmp configure.user
fi
# OMNeT++'s environment script requires its source directory as the working directory.
set +u
source setenv -f
set -u
if [[ ! -f Makefile.inc ]]; then
    WITH_QTENV=no WITH_OSG=no WITH_OSGEARTH=no CC="$CC" CXX="$CXX" ./configure "$@"
fi
# Flex 2.7 renamed the underlying buffer struct. Its public typedef is stable.
for grammar in src/common/expression.y src/nedxml/msg2.y src/nedxml/ned2.y; do
    if grep -q 'yy_buffer_state \*handle' "$grammar"; then
        sed 's/yy_buffer_state \*handle/YY_BUFFER_STATE handle/' "$grammar" > "$grammar.tmp"
        mv "$grammar.tmp" "$grammar"
    fi
done
if [[ $platform == Darwin ]] && grep -Fq 'createMathFunction("hypot", hypot)' src/common/exprnodes.cc; then
    # Newer macOS SDKs expose both two- and three-argument hypot overloads.
    sed 's/createMathFunction("hypot", hypot)/createMathFunction("hypot", +[](double x, double y) { return hypot(x, y); })/' \
        src/common/exprnodes.cc > src/common/exprnodes.cc.tmp
    mv src/common/exprnodes.cc.tmp src/common/exprnodes.cc
fi
make -j"${JOBS:-2}" MODE=release base
set +u
source "$INET_ROOT/setenv" -q
set -u
for path in "$INET_ROOT" "$SIMU5G_ROOT"; do
    make -C "$path" makefiles
    make -C "$path" -j"${JOBS:-2}" MODE=release
done
export "$library_path_env=$OMNETPP_ROOT/lib:$INET_ROOT/src:$SIMU5G_ROOT/src"
mkdir -p "$root/build/native"
upstream="$root/build/native/upstream"
mkdir -p "$upstream"
(
    cd "$SIMU5G_ROOT/simulations/NR/standalone"
    opp_run -u Cmdenv -n "$INET_ROOT/src:$SIMU5G_ROOT/src:$SIMU5G_ROOT/simulations" \
        -l "$INET_ROOT/src/INET" -l "$SIMU5G_ROOT/src/simu5g" \
        -f omnetpp.ini -c VoIP-DL --sim-time-limit=1s \
        --output-scalar-file="$upstream/native.sca" --output-vector-file="$upstream/native.vec"
) >"$upstream/simulation.log" 2>&1
test -s "$upstream/native.sca"
cd "$root"
"$python" scripts/patch_simu5g.py "$SIMU5G_ROOT"
make -C "$SIMU5G_ROOT" -j"${JOBS:-2}" MODE=release
cmake -S . -B build/native -DCMAKE_CXX_COMPILER="$CXX" -DCMAKE_BUILD_TYPE=Release
cmake --build build/native
"$python" scripts/build_manifest.py
