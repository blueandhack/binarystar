---
title: "Download and serve GGUF models with llama-swap"
description: "Find models on Hugging Face, check if a quantization fits one node, copy weights from a Synology NAS and serve a GGUF model through the hub."
---

# Getting more models

Choose **Models** in either hub. On the home network, open `http://pollux.local/models/`. Over Tailscale, use `http://pollux/models/`. Both pages show both boxes. It asks for the hub's password (see [Signing in](../architecture/access.md#signing-in)).

**Library** lists every model on the NAS and on both boxes: where each version is, which are served, the size, and, once opened, the model card: maker, architecture, parameters, context, license, base model, downloads, and the Hugging Face README. Cards are fetched by the box that serves the page and kept for a week in `$MODELS_DIR/.library`.

[![Library showing storage and serving labels for each model, with one model stored only on the NAS](../assets/screenshots/library.webp)](../assets/screenshots/library.webp)

*In this sample library, both boxes serve Qwen4. Expand the last row to see models stored only on the NAS.*

Loom packages show their settings from `model.json` and the card of the loom-fun repo they came from; Halogen packages (`.hgn` files) are listed as one version each. Models built on the boxes (`local/`) show the card of the Hugging Face repo they were published to, listed in `models/published.json`.

Use **Copy to NAS** to archive a version and **Copy to `<box>`** to bring it back. Confirm that the copy is complete before removing local weights. The library can list a model even if the current llama-swap configuration uses a different checkpoint from that repository.

## Download and serve a model

To get a new model, paste any Hugging Face link: a repo, a folder (`/tree/main/UD-Q4_K_XL`), or a file (`/blob/main/x.gguf`). The page lists each GGUF version with its size. It marks each as fitting one box, needing cluster mode, or too big, and as "tight" when it leaves little room for context. It also shows whether the box or the NAS already has it.

Pick the box and press Download. Downloads run one at a time per box over a single connection, resume after dropped connections, check each file's SHA-256, join mradermacher-style `.partXofY` files, and can copy the result to the NAS. If the NAS already has the model, the page offers to copy it from there instead.

[![Download results with Q4_K_M selected, marked as fitting one box and available to copy from the NAS](../assets/screenshots/download.webp)](../assets/screenshots/download.webp)

*Example results after **Check**. The selected version has an **On NAS** label, so **Copy from NAS to pollux** saves a second download.*

### Serve a GGUF

1. Wait for the box to be idle. **Serve on `<box>`** writes to the active llama-swap configuration. Reloading that file unloads all models on the box, which can lose a running video job.
2. Use the returned ID at `http://<box>:8080/v1` over Tailscale. The fetcher sets a 65,536-token context for weights up to 60 GiB and 32,768 above that. It rejects weights over 104 GiB. [Cluster mode](../start/cluster.md) supports the specific models in `cluster/serve.sh`.
3. Check the model on its own. In Phase 2 the new entry reserves the whole [memory pool](../architecture/memory.md#measuring-memory) until measured. Record the engine’s actual capabilities and memory use before sharing the pool.
4. To expose the ID to apps, add a matching route to `gateway/litellm.yaml` and run `make gateway` on pollux. [Check the gateway](clients.md#check-the-gateway) with the new ID.

The fetcher edits the box’s local copy. Compare it with your committed config before the next deployment so you keep additions made through the hub. `make up` starts the fetcher and `make fetcher` restarts it.

## Model and agent guide

Its **Guide** says which served model to use for what, what makes a model worth downloading (memory, active parameters, quantization, tool calls), and how to connect a coding agent: copyable settings for pi, OpenCode, Claude Code, Codex CLI, Aider, Continue and Cline, filled in for the model picked. The gateway answers OpenAI's Chat Completions and Responses APIs and Anthropic's Messages API, so all of them connect directly. The model list in the guide (`GM` in `models/fetcher/page/models.js`) is kept by hand, like the advice beside it.

See [NAS storage](../operations/storage.md) and [client setup](clients.md).

## Changing the Models page

The Models page is the package `models/fetcher/`, run as `python3 -m fetcher` on both boxes. Its `__init__.py` lists the modules, each using only those above it:

- `base`: this box and the other, the drives, small helpers.
- `files`: which files make a version.
- `hf`: Hugging Face links and versions.
- `serving`: the llama-swap config.
- `jobs`: the downloads as the page sees them.
- `worker`: the one download or copy running.
- `library`: the models and their cards.
- `server`: the page and its API.

The page itself is in `page/`: `models.html` with `models.css` and `models.js`, inlined when it starts.

`make test` runs its tests (on a Mac: `cd models && python3 -m unittest test_fetcher`). They use a fake Hugging Face, a fake fetcher for the other box and scratch folders, and refuse every other URL. To deploy, copy the folder (`git archive HEAD models/fetcher | ssh <box> 'cd ~/binarystar && tar -xf -'`), then run `make fetcher` on each box. A download running then stops, and starts again where it stopped.

