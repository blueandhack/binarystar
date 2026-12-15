# Halogen's image with the security fixes its own image doesn't have yet (Trivy, host/updates.py
# scan): every package Debian has an update for, and Python packages raised to their fixed
# versions, each kept below its next major. pip check stops the build if anything no longer fits.
# make up builds it as binarystar/halogen, and halogen-ctl starts the models from it.
# HALOGEN_IMAGE (.env, llm/compose.yaml) picks the Halogen release. Drop a Python line once Halogen's
# own image has the fix; README, Engines, has the test to run after a change here. It also patches
# the entrypoint (gtt-wait.py, below).
ARG HALOGEN_IMAGE
FROM ${HALOGEN_IMAGE}
# Only packages whose update comes from Debian itself (README, "Updates and vulnerabilities"): a
# package from another repository keeps the version the image was built with.
RUN apt-get update \
 && apt-get install -y --only-upgrade --no-install-recommends \
      $(apt-get -s upgrade | awk '/^Inst / && / \([^ ]+ (Debian|Ubuntu)[-:]/ {print $2}') \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --root-user-action=ignore "pip>=26.2.0,<27" \
 && pip install --no-cache-dir --root-user-action=ignore "pillow>=13.0.0,<14" "certifi>=2026.10.18" \
      "filelock>=4.3.0,<5" \
 && pip check
# The entrypoint's wait after its engine exits counts the whole box's GPU memory, so beside another
# model every unload took 7 s instead of 1 (gtt-wait.py has why and what changes).
COPY gtt-wait.py /tmp/gtt-wait.py
RUN python3 /tmp/gtt-wait.py /usr/local/bin/entrypoint.sh && rm /tmp/gtt-wait.py
