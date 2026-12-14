# Getting more models

Choose **Models** in either hub. On the home network, open `http://pollux.local/models/`. Over Tailscale, use `http://pollux/models/`. Both pages show both boxes. It asks for the hub's password (see [Signing in](../architecture/access.md#signing-in)).

**Library** lists every model on the NAS and on both boxes: where each version is, which are served, the size, and, once opened, the model card: maker, architecture, parameters, context, license, base model, downloads, and the Hugging Face README. Cards are fetched by the box that serves the page and kept for a week in `$MODELS_DIR/.library`.

Loom packages show their settings from `model.json` and the card of the loom-fun repo they came from; Halogen packages (`.hgn` files) are listed as one version each. Models built on the boxes (`local/`) show the card of the Hugging Face repo they were published to, listed in `models/published.json`.

Each version offers **Copy to `<box>`** (from the NAS), **Copy to NAS** (when only a box has it) and **Serve on `<box>`**. A version over one box's limit is offered only to castor, where cluster mode runs. The NAS keeps a copy of everything, so a model a box no longer needs can be deleted from it and copied back in minutes.

## Download and serve a model

To get a new model, paste any Hugging Face link: a repo, a folder (`/tree/main/UD-Q4_K_XL`), or a file (`/blob/main/x.gguf`). The page lists each GGUF version with its size. It marks each as fitting one box, needing cluster mode, or too big, and as "tight" when it leaves little room for context. It also shows whether the box or the NAS already has it.

Pick the box and press Download. Downloads run one at a time per box over a single connection, resume after dropped connections, check each file's SHA-256, join mradermacher-style `.partXofY` files, and can copy the result to the NAS. If the NAS already has the model, the page offers to copy it from there instead.

**Serve on `<box>`** adds a finished model to that box's llama-swap config, and it is usable at `http://<box>:8080/v1` within seconds. For the gateway, also add it to `gateway/litellm.yaml`. Sign in through the hub. The fetcher on `:8090` answers only the hub and the other box, and rejects requests that another site could send through your browser. It starts with `make up`; `make fetcher` restarts it.

## Model and agent guide

Its **Guide** says which served model to use for what, what makes a model worth downloading (memory, active parameters, quantization, tool calls), and how to connect a coding agent: copyable settings for pi, OpenCode, Claude Code, Codex CLI, Aider, Continue and Cline, filled in for the model picked. The gateway answers OpenAI's Chat Completions and Responses APIs and Anthropic's Messages API, so all of them connect directly. The model list in the guide (`GM` in `fetcher.py`) is kept by hand, like the advice beside it.

See [NAS storage](../operations/storage.md) and [client setup](clients.md).
