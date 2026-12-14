#!/bin/sh
# Builds RADE (FreeDV's Radio Autoencoder, V1 + V2) for the bridge's FreeDV mode: FreeDV's rade_c library (with Opus and
# its speech model, fetched by rade_c's own build) and our small wrapper ft897_rade.cpp, into pi/rade/lib/.
#   Needs: git, cmake, autoconf, automake, libtool, g++  (sudo apt-get install -y cmake libtool autoconf automake g++)
#   Downloads (about 330 MB): rade_c from github.com/freedv/rade_c, Opus from github.com/xiph/opus and its speech model
#   opus_data-....tar.gz from media.xiph.org (its checksum is checked), freedv-backend's call-sign code from
#   github.com/freedv/freedv-backend. Versions are pinned below. Build takes 10-30 minutes on a Pi; it runs at low
#   priority so a running bridge isn't disturbed.  Usage: rade/build-rade.sh [build folder, default ~/rade-build]
set -e
RADE_COMMIT=79e3374f1cebd8bbccf037243c7f6d83b1ebac14      # freedv/rade_c main, 2026-11-30 (V1 + V2, both stable)
BACKEND_TAG=v1.0.1                                        # freedv/freedv-backend, as used by FreeDV 2.4.1
HERE=$(cd "$(dirname "$0")" && pwd)
B=${1:-$HOME/rade-build}
JOBS=${JOBS:-2}
mkdir -p "$B"; cd "$B"
for t in git cmake autoconf automake libtoolize g++; do
    command -v $t >/dev/null || { echo "$t is missing: sudo apt-get install -y cmake libtool autoconf automake g++"; exit 1; }
done

if [ ! -d rade_c/.git ] || [ "$(git -C rade_c rev-parse HEAD 2>/dev/null)" != "$RADE_COMMIT" ]; then
    echo "== fetching rade_c $RADE_COMMIT"
    rm -rf rade_c; git init -q rade_c
    git -C rade_c remote add origin https://github.com/freedv/rade_c
    git -C rade_c fetch -q --depth 1 origin $RADE_COMMIT; git -C rade_c checkout -q FETCH_HEAD
fi
if [ ! -f rade_c/build/src/librade.so ]; then
    echo "== building rade_c (and Opus with FARGAN)"
    mkdir -p rade_c/build; cd rade_c/build
    nice -n 19 cmake -DCMAKE_BUILD_TYPE=Release .. >/dev/null
    nice -n 19 make -j$JOBS rade lpcnet_demo rade_tx_wav rade_rx_wav
    cd "$B"
fi

if [ ! -d freedv-backend/.git ]; then
    echo "== fetching freedv-backend $BACKEND_TAG (call-sign code)"
    git clone -q --depth 1 --branch $BACKEND_TAG https://github.com/freedv/freedv-backend
fi
mkdir -p shim/pipeline shim/util/logging
cp freedv-backend/src/pipeline/rade_text.cpp freedv-backend/src/pipeline/rade_text.h freedv-backend/src/pipeline/ldpc_*.cpp \
   freedv-backend/src/pipeline/ldpc_*.h freedv-backend/src/pipeline/HRA_56_56.h shim/pipeline/
cat > shim/util/logging/ulog.h <<'EOF'
/* stand-in for freedv-backend's logger: rade_text's diagnostics are not needed */
#define log_info(...) ((void)0)
#define log_debug(...) ((void)0)
#define log_warn(...) ((void)0)
#define log_error(...) ((void)0)
EOF

OP=rade_c/build/build_opus-prefix/src/build_opus
echo "== building the wrapper"
nice -n 19 g++ -O2 -std=c++17 -fPIC -shared -o shim/libft897rade.so \
    "$HERE/ft897_rade.cpp" shim/pipeline/rade_text.cpp shim/pipeline/ldpc_encode.cpp shim/pipeline/ldpc_decode.cpp \
    -DHAVE_CONFIG_H -include $OP/config.h -Ishim/pipeline -Irade_c/src -I$OP -I$OP/include -I$OP/dnn -I$OP/celt -I$OP/silk \
    -Lrade_c/build/src -lrade $OP/.libs/libopus.a -lm -Wl,-rpath,'$ORIGIN'

mkdir -p "$HERE/lib"
cp -L rade_c/build/src/librade.so* "$HERE/lib/" 2>/dev/null || true
cp rade_c/build/src/librade.so.0.1 "$HERE/lib/" 2>/dev/null || true
cp shim/libft897rade.so "$HERE/lib/"
cp rade_c/LICENSE "$HERE/lib/LICENSE.rade_c"; cp freedv-backend/LICENSE "$HERE/lib/LICENSE.freedv-backend"
[ -f $OP/COPYING ] && cp $OP/COPYING "$HERE/lib/LICENSE.opus"
echo "$RADE_COMMIT $BACKEND_TAG" > "$HERE/lib/VERSION"
echo "== done: $(ls "$HERE/lib")"
