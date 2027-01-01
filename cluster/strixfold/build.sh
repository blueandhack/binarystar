#!/usr/bin/env bash
# Build StrixFold (akamotaco/StrixFoldQ, DeepSeek V4.1 Flash on two Strix Halo boxes) at STRIXFOLD_COMMIT:
#   make strixfold       # on castor; about 20 minutes and 31 GB of image
# The image, from the project's own Containerfile, holds ROCm and Python. The engine and its GPU kernels are
# built in it and land in STRIXFOLD_DIR (default: strixfold beside this repo's folder), next to the model.
# Every download is checked against a pinned SHA-256. Nothing is installed on the box.
set -euo pipefail
here="$(cd "$(dirname "$0")/../.." && pwd)"
. "$here/host/dotenv.sh"; dotenv "$here/.env"
commit="${STRIXFOLD_COMMIT:?copy STRIXFOLD_COMMIT and STRIXFOLD_IMAGE from .env.example into .env}"
image="${STRIXFOLD_IMAGE:?copy STRIXFOLD_COMMIT and STRIXFOLD_IMAGE from .env.example into .env}"
dir="${STRIXFOLD_DIR:-$(dirname "$here")/strixfold}"
mkdir -p "$dir"; cd "$dir"

if [ "$(git -C src rev-parse HEAD 2>/dev/null)" != "$commit" ]; then
  [ ! -e src ] || { echo "$dir/src is another version: move it away first" >&2; exit 1; }
  git init -q src
  git -C src fetch -q --depth 1 https://github.com/akamotaco/StrixFoldQ.git "$commit"
  git -C src checkout -q FETCH_HEAD
fi
docker build -t "$image" --label "org.opencontainers.image.revision=$commit" -f src/packaging/podman/Containerfile src/packaging/podman

build=(docker run --rm -u "$(id -u):$(id -g)" --cpus 8 --cpu-shares 128 --memory 24g -e HOME=/w -v "$dir:/w" -w /w)
"${build[@]}" "$image" bash -euc '
  mkdir -p dl opt venvs
  [ -x opt/zig/zig ] || { wget -q -O dl/zig.txz https://ziglang.org/download/0.17.0/zig-x86_64-linux-0.17.0.tar.xz
    echo "1cbe9df9f27e6b78d14ccbca43b6703a404ef79ef1c463de901d7f088d4e2026  dl/zig.txz" | sha256sum -c
    tar -xf dl/zig.txz -C opt; ln -sfn zig-x86_64-linux-0.17.0 opt/zig; }
  W=triton-3.8.0+git675c5987.rocm10.1.0a20260822-cp313-cp313-linux_x86_64.whl
  [ -d venvs/triton ] || { wget -q -O "dl/$W" "https://rocm.nightlies.amd.com/whl-multi-arch/${W/+/%2B}"
    echo "1bab2eeb8f4beccad389a497a45b3018fa6291ab93c577f04b1376cf12422499  dl/$W" | sha256sum -c
    python3.13 -m venv venvs/triton; venvs/triton/bin/pip -q install --no-deps "dl/$W"; }
  [ -d venvs/inputs ] || { python3.13 -m venv venvs/inputs
    venvs/inputs/bin/pip -q install --no-deps --require-hashes -r src/tools/dsv41-hip/requirements-inputs.lock.txt --extra-index-url https://download.pytorch.org/whl/cpu; }
  # Pillow opens the JPEG pictures of a chat, for the Python of the image itself (serve.conf, PIL_PATH)
  P=pillow-13.0.0-cp314-cp314-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl
  [ -d "pil/${P%%-cp*}.dist-info" ] || { rm -rf pil; wget -q -O "dl/$P" "https://files.pythonhosted.org/packages/1d/f2/1371707ce438ba9a43f9d24089828494ec6f9396e28cd7903aa704dd6306/$P"
    echo "e91c2b1cbeae768c98752e67e717e283d68dae45717b41f2d91eaee648e37b7d  dl/$P" | sha256sum -c
    python3 -m pip -q install --no-index --no-deps --target pil "dl/$P"; }'
"${build[@]}" --network none "$image" bash -euc '
  export ZIG=/w/opt/zig/zig ZIG_LOCAL_CACHE_DIR=/w/zc ZIG_GLOBAL_CACHE_DIR=/w/zg
  F=../../../zig/src/families/dsv41/fixtures
  cd src/tools/dsv41-hip/tri
  /w/venvs/triton/bin/python aot_build.py $F/launches.json /w/kit/gfx1151 --extra $F/derived_launches.json --jobs 8 | tail -5
  cd /w/src; $ZIG build -j8 native-hip -Dhip-triton-kit=/w/kit/gfx1151 -Doptimize=ReleaseFast'
mkdir -p deploy
printf '{"commit": "%s", "tree": "%s"}\n' "$commit" "$(git -C src rev-parse 'HEAD^{tree}')" > deploy/DEPLOY.json
ln -sfn /w/src/zig-out/native-hip deploy/native-hip; ln -sfn /w/bundle/ds-kit deploy/ds-kit
echo "built $image and the engine in $dir"
