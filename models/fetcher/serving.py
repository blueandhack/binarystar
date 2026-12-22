"""This box's llama-swap config: which models it serves, and adding a downloaded one to it."""
import os
import re

from .base import GiB, LLM_CONFIG, MODELS, ONE_BOX, SPLIT, joined
from .files import files_matching, have_bytes


def served_text():
    """This box's llama-swap config without its comments (they mention models that are not served)."""
    if not LLM_CONFIG.exists():
        return ""
    return "\n".join(ln for ln in LLM_CONFIG.read_text().splitlines() if not ln.lstrip().startswith("#"))


def serve_it(body):
    """Add a downloaded model to this box's llama-swap config (llama-swap reloads it by itself)."""
    if not LLM_CONFIG.exists():
        raise ValueError("This box's llama-swap config is not mounted.")
    repo, pattern = body["repo"], body["pattern"]
    files = sorted(files_matching(MODELS, repo, joined(pattern)))
    if not files:
        raise ValueError("Download it first.")
    first = files[0]
    mid = re.sub(r"[^a-z0-9.]+", "-", SPLIT.sub("", os.path.basename(first)).lower().removesuffix(".gguf")).strip("-")
    text = LLM_CONFIG.read_text()
    if re.search(rf"^  {re.escape(mid)}:\s*$", text, re.M):
        return {"id": mid, "already": True}
    size = have_bytes(MODELS, repo, pattern)
    if size > ONE_BOX:
        raise ValueError(f"{size / GiB:.0f} GiB is too big for one box; serve it with cluster mode (cluster/serve.sh).")
    ctx = 32768 if size > 60 * GiB else 65536
    # Under llama-swap's capacity router (castor.yaml) a model without a size would load beside
    # anything. Until someone measures it, a new one claims the whole pool: it runs alone.
    pool = re.search(r"^ +use: capacity\b.*?^ +pools:\s*\n +(\w+): *(\d+)", text, re.M | re.S)
    entry = (f"  {mid}:\n"
             f"    name: \"{repo.split('/')[1]} ({os.path.basename(first)})\"\n"
             f"    # added by the model fetcher; adjust -c (context) to taste\n"
             + (f"    capacities: {{{pool[1]}: {pool[2]}}}   # all of the box until measured (routing below)\n"
                if pool else "") +
             f"    cmd: |\n"
             f"      ${{server}}\n"
             f"      -m /models/{repo}/{first}\n"
             f"      -c {ctx}\n")
    new, n = re.subn(r"^models:\s*\n", "models:\n" + entry + "\n", text, count=1, flags=re.M)
    if not n:
        raise ValueError("Could not find 'models:' in the config.")
    LLM_CONFIG.write_text(new)   # in place: the file is bind-mounted into the llm container
    return {"id": mid, "already": False}
