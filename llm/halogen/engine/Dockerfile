# Halogen's image with the security fixes its own image doesn't have yet (Trivy, host/updates.py
# scan): Debian's updates for the packages below, and Python packages raised to their fixed
# versions, each kept below its next major. pip check stops the build if anything no longer fits.
# make up builds it as binarystar/halogen, and halogen-ctl starts the models from it.
# HALOGEN_IMAGE (.env, llm/compose.yaml) picks the Halogen release. Drop a line once Halogen's own
# image has the fix; README, Engines, has the test to run after a change here.
ARG HALOGEN_IMAGE
FROM ${HALOGEN_IMAGE}
RUN apt-get update \
 && apt-get install -y --only-upgrade --no-install-recommends \
      openssl libssl3t64 openssl-provider-legacy zlib1g libzstd1 apt libapt-pkg7.0 \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --root-user-action=ignore "pillow>=13.0.0,<14" "certifi>=2026.10.18" \
 && pip check
