#!/usr/bin/env python3
"""Repeatable speed check: run your own prompts against each model and record
prompt-processing and generation speed.

    python3 bench/bench.py --base http://castor:8080/v1 --model qwen3-coder-next
    python3 bench/bench.py --base http://pollux:8080/v1 --model gpt-oss-120b --runs 5

Point --base at a box's llama-swap (:8080), not the gateway: llama-server's
`timings` give exact speeds, and the gateway may drop them. The first run of a
model includes its load time and is reported separately, not averaged.

Writes one JSON line per run to bench/results/<date>.jsonl and, with
--textfile, the latest averages to ops/textfile/bench.prom for Grafana.
Standard library only.
"""
import argparse
import datetime as dt
import json
import pathlib
import statistics
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent


def chat(base, model, prompt, max_tokens, key):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
    }).encode()
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body,
                                 # urllib's default "Accept-Encoding: identity" makes llama-swap send
                                 # that header twice, and Loom drops such requests. Nothing compresses
                                 # these replies, so asking for gzip is safe.
                                 headers={"Content-Type": "application/json",
                                          "Accept-Encoding": "gzip, deflate",
                                          "Authorization": f"Bearer {key}"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=3600) as r:
        out = json.load(r)
    wall = time.monotonic() - t0
    usage = out.get("usage", {})
    t = out.get("timings") or {}
    gen = t.get("predicted_per_second")
    if gen is None and usage.get("completion_tokens"):
        gen = usage["completion_tokens"] / wall   # fallback: includes prompt time
    return {
        "wall_s": round(wall, 2),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "pp_tok_s": round(t["prompt_per_second"], 1) if "prompt_per_second" in t else None,
        "gen_tok_s": round(gen, 1) if gen else None,
        "exact": "predicted_per_second" in t,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="OpenAI-compatible base URL, e.g. http://castor:8080/v1")
    ap.add_argument("--model", required=True)
    ap.add_argument("--prompts", default=str(ROOT / "prompts"), help="folder of .txt prompts")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--max-tokens", type=int, default=512)
    ap.add_argument("--key", default="none")
    ap.add_argument("--textfile", action="store_true", help="write ops/textfile/bench.prom")
    a = ap.parse_args()

    prompts = sorted(pathlib.Path(a.prompts).glob("*.txt"))
    if not prompts:
        raise SystemExit(f"no .txt prompts in {a.prompts}")

    results_dir = ROOT / "results"
    results_dir.mkdir(exist_ok=True)
    log = results_dir / f"{dt.date.today()}.jsonl"
    summary = {}

    warm = chat(a.base, a.model, "Say OK.", 8, a.key)
    print(f"{a.model}: first request (includes load) {warm['wall_s']}s")

    with log.open("a") as f:
        for p in prompts:
            text = p.read_text()
            runs = []
            for i in range(a.runs):
                r = chat(a.base, a.model, text, a.max_tokens, a.key)
                r.update(model=a.model, prompt=p.stem, run=i, ts=dt.datetime.now().isoformat(timespec="seconds"))
                f.write(json.dumps(r) + "\n")
                runs.append(r)
            gen = [r["gen_tok_s"] for r in runs if r["gen_tok_s"]]
            pp = [r["pp_tok_s"] for r in runs if r["pp_tok_s"]]
            summary[p.stem] = (statistics.median(gen) if gen else None, statistics.median(pp) if pp else None)
            print(f"  {p.stem:<24} gen {summary[p.stem][0]} tok/s   prompt {summary[p.stem][1]} tok/s"
                  + ("" if runs[0]["exact"] else "   (estimated: no llama-server timings)"))

    if a.textfile:
        prom = ROOT.parent / "ops" / "textfile" / "bench.prom"
        lines = ["# HELP bstar_bench_tokens_per_second Median speed from bench/bench.py",
                 "# TYPE bstar_bench_tokens_per_second gauge"]
        for stem, (gen, pp) in summary.items():
            if gen:
                lines.append(f'bstar_bench_tokens_per_second{{model="{a.model}",prompt="{stem}",phase="generation"}} {gen}')
            if pp:
                lines.append(f'bstar_bench_tokens_per_second{{model="{a.model}",prompt="{stem}",phase="prompt"}} {pp}')
        # Keep other models' lines; replace this model's.
        old = [l for l in prom.read_text().splitlines()[2:] if f'model="{a.model}"' not in l] if prom.exists() else []
        tmp = prom.with_suffix(".tmp")
        tmp.write_text("\n".join(lines[:2] + old + lines[2:]) + "\n")
        tmp.replace(prom)
    print(f"results: {log}")


if __name__ == "__main__":
    main()
