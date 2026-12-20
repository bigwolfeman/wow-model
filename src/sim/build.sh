#!/usr/bin/env bash
# build.sh — Linux/gcc build of libduelcore.so + C tests.
# Usage: ./build.sh [--test]
# -ffp-contract=off keeps float results identical to the MSVC /fp:precise build.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build

CXXFLAGS="-O2 -std=c++17 -fPIC -ffp-contract=off -fopenmp -Wall -Wno-unused-function"
SRC="src/engine.cpp src/combat.cpp src/obs.cpp src/bots.cpp"

g++ $CXXFLAGS -DDUELCORE_BUILD -fvisibility=hidden -shared $SRC -o build/libduelcore.so -lm
g++ $CXXFLAGS tests/test_engine.cpp $SRC -o build/test_engine -lm
echo "build OK"

if [[ "${1:-}" == "--test" ]]; then
    ./build/test_engine
fi
