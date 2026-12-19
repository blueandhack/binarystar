# hyukudan's strix-halo-engine-lab, the engine of DeepSeek V4.1 Flash in cluster mode
# (cluster/serve.sh deepseek, cluster/rpc-worker.sh deepseek). Built for gfx1151 at a pinned commit,
# in the ROCm image its CI uses, with its own packaging script; nothing is installed on the box.
#   make strix        # builds $STRIX_IMAGE (about 20 minutes, most of the CPU)
# The commit and the image tag are pinned in .env.example (STRIX_COMMIT, STRIX_IMAGE): move both together.
ARG ROCM_IMAGE=docker.io/rocm/dev-ubuntu-24.04@sha256:21801c0ba1bc4aba31f81ab11fe576c43daa7f2c7f42bac7baaa4d2f75273f86

FROM ${ROCM_IMAGE} AS build
ARG STRIX_COMMIT
RUN test -n "$STRIX_COMMIT" || { echo "set STRIX_COMMIT (make strix reads it from .env)" >&2; exit 1; }
RUN apt-get update >/dev/null \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates cmake ninja-build hip-dev dpkg-dev rpm file git >/dev/null \
 && rm -rf /var/lib/apt/lists/*
# Fetch exactly the pinned commit (a branch could move under the same name).
RUN git init -q /src && cd /src \
 && git remote add origin https://github.com/hyukudan/strix-halo-engine-lab.git \
 && git fetch -q --depth 1 origin "$STRIX_COMMIT" && git checkout -q FETCH_HEAD \
 && test "$(git rev-parse HEAD)" = "$STRIX_COMMIT"
WORKDIR /src
RUN bash packaging/package.sh build/pkg-hip hip --hip-archs gfx1151 --rpath /opt/rocm/lib \
 && bash packaging/package.sh build/pkg-host host \
 && mkdir /strix \
 && for t in build/pkg-hip/strix-hip-*.tar.gz build/pkg-host/strix-*.tar.gz; do tar -xzf "$t" -C /strix; done \
 && test -x /strix/usr/bin/strix-deepseek41-serve

# The engine needs only ROCm's runtime libraries, which the same image has (checked with ldd).
FROM ${ROCM_IMAGE}
ARG STRIX_COMMIT
LABEL org.opencontainers.image.source="https://github.com/hyukudan/strix-halo-engine-lab" \
      org.opencontainers.image.revision="${STRIX_COMMIT}"
COPY --from=build /strix /strix
ENV PATH=/strix/usr/bin:$PATH
