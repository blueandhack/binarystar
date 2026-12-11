# Docling with the security fixes its image lacks. All its findings are in the copy of Ray it ships
# (for its Ray engine; this lab runs the local one, but Docling imports Ray at start anyway): the
# Java jars Ray's cluster mode uses, deleted here, and Ray's own copies of aiohttp and multidict,
# raised to the fixed versions; Docling's own pip is raised too. pip check stops the build if
# anything no longer fits.
# The base is pinned by digest, so Renovate proposes each new Docling build.
FROM quay.io/docling-project/docling-serve-cpu:latest@sha256:4aa5cf04cd973a27af3e220fdc3b2b13b673250faf3b7afa4712a839bd95c000
RUN R=$(python3 -c "import ray, os; print(os.path.dirname(ray.__file__))") \
 && T="$R/_private/runtime_env/agent/thirdparty_files" \
 && rm -rf "$R/jars" "$T"/aiohttp "$T"/aiohttp-*.dist-info "$T"/multidict "$T"/multidict-*.dist-info \
 && pip install --no-cache-dir --no-deps --target "$T" "aiohttp>=3.14.4,<4" "multidict>=6.9.1,<7" \
 && pip install --no-cache-dir "pip>=26.2.0,<27" \
 && pip check
