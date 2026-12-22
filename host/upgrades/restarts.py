"""What an upgrade restarts on this box: the make targets its files, or the .env pins it moves, need.
"""

from .base import REPO, sh
from .rebuilds import inspect

def here(project):
    rc, out, _ = sh("docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={project}")
    return rc == 0 and bool(out.strip())


def targets(files, env_keys=()):
    """The make targets a change to these files needs on this box: [(target, what it restarts)]."""
    out = []
    def add(t, what):
        if t not in [x for x, _ in out]:
            out.append((t, what))
    keys = set(env_keys)
    for f in files:
        if f == ".env.example" and not keys:
            continue
        if f.startswith("llm/"):
            add("up", "model server: every model unloads (make up)")
        elif f.startswith("gateway/") and here("gateway"):
            add("gateway", "chat page services that changed (make gateway)")
        elif f.startswith("ops/"):
            if here("ops") and (REPO / "ops").exists():
                if f.startswith("ops/grafana") or f == "ops/prometheus.yml" or f == "ops/compose.yaml":
                    if inspect(["prometheus"]):
                        add("monitor", "Prometheus, Grafana (make monitor)")
                add("node", "metrics exporters (make node)")
        elif f.startswith("hub/"):
            add("hub", "hub: a few seconds (make hub)")
        elif f.startswith("models/"):
            add("fetcher", "Models page (make fetcher)")
    for k in keys:              # a pin in .env: whatever reads it
        rc, out_, _ = sh("grep", "-rlE", rf"\$\{{{k}\b|\$\({k}\)", "llm", "gateway", "ops", "hub", "models", "Makefile")
        for f in out_.split():
            for t in targets([f]):
                add(*t)
    return out
