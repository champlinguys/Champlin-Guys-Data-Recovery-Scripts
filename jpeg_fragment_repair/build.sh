#!/bin/sh
# Build the two C helpers into ./build (needs gcc). Run once after cloning / after editing csrc/.
set -e
cd "$(dirname "$0")"; mkdir -p build
gcc -O2 -shared -fPIC -o build/jdec.so  csrc/jdec.c  -lm
gcc -O2 -shared -fPIC -o build/jcoef.so csrc/jcoef.c
echo "built build/jdec.so build/jcoef.so"
