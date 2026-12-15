#!/usr/bin/env python3
"""Run at image build (Dockerfile): a fix to Halogen's entrypoint for two models loaded at once.

After its engine exits, the entrypoint waits up to 6 s for the box's GTT in use to fall under 1 GiB,
and warns of a driver leak (Halogen's issue #79) if it stays at 2 GiB or more. The figure is the
whole box's, so with another model loaded it never falls that far: every unload on castor took 7 s
instead of 1 and warned of a leak that wasn't there. Patched to wait for, and warn about, the GTT
in use beyond what the box held when this container started, before its engine took any.

Halogen's EULA allows changing your own copy for your own use. If a release changes these lines,
the build stops here: check whether it still needs the fix, then change or drop this patch."""
import sys

PATH = sys.argv[1] if len(sys.argv) > 1 else "/usr/local/bin/entrypoint.sh"
s = open(PATH).read()

FUNC = "wd_gtt_after_exit() {\n"
EDITS = [
    ('    [ "$q" -lt 10 ] && break\n',
     '    [ "$q" -lt $((HG_GTT_BASE + 10)) ] && break\n'),
    ('  if [ "$q" != "?" ] && [ "$q" -ge 20 ]; then\n',
     '  if [ "$q" != "?" ] && [ "$q" -ge $((HG_GTT_BASE + 20)) ]; then\n'),
    ('  echo "halogen: GTT in use after the engine exited: ${g} GiB (${t}s after)" >&2\n',
     '  echo "halogen: GTT in use after the engine exited: ${g} GiB (${t}s after; $((HG_GTT_BASE / 10)).$((HG_GTT_BASE % 10)) GiB before this start)" >&2\n'),
]
start = s.find(FUNC)
end = s.find("\n}\n", start)
if start < 0 or end < 0:
    sys.exit(f"gtt-wait.py: {FUNC.strip()} not found in {PATH}")
body = s[start:end]
for old, new in EDITS:
    if body.count(old) != 1:
        sys.exit(f"gtt-wait.py: expected line not found once in wd_gtt_after_exit: {old.strip()}")
    body = body.replace(old, new)
# The function is defined at the top level, which runs before the engine starts: read the GTT the box
# holds then, once, right after the definition.
base = ('\nHG_GTT_BASE=$(wd_gtt_tenths)\n'
        'case "$HG_GTT_BASE" in ""|*[!0-9]*) HG_GTT_BASE=0 ;; esac')
s = s[:start] + body + "\n}" + base + s[end + 2:]
open(PATH, "w").write(s)
print("gtt-wait.py: wd_gtt_after_exit now waits for the GTT this container added")
