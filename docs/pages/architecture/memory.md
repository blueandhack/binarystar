# Sharing memory

Each box keeps as many models loaded as fit in its memory (llama-swap's capacity router, the `routing` block at the end of `castor.yaml` and `pollux.yaml`), so two chats or two agents can use two models on one box at once without either waiting for a reload. Each model declares its size in GiB (`capacities.mem`) against its box's pool.

## Castor

On castor the pool is 110 GiB; castor has 122 GiB free with nothing loaded, and the rest caches Halogen's lookup tables and runs the box. Measured 2026-12-11, each model alone after one request: `qwen4-35b-a3b`, `qwen4-35b` and `qwen4-35b-cyber` 54 each (on Halogen 0.23.1, and again on 0.23.2; `qwen4-35b-pi` and `qwen4-35b-pi-uncensored` too, measured 2026-12-13), `qwen3.8-flash-next` 91, `qwen3.8-flash-next-1m` 101, `minimax-m2.5` 108.

Each Qwen4 is declared as 60, six more than measured, for the part of its 19 GiB lookup table it reads while it works. So every model takes castor to itself: two Qwen4s (108 as measured) left castor too little memory for their lookup tables, and on 2026-12-14 the kernel stalled compacting memory until Halogen stopped answering (see [Design decisions](../knowledge/decisions.md#one-35b-model-at-a-time-on-castor)).

## Eviction and concurrency

A model that doesn't fit unloads the idle models that cost least to lose (`evict_cost`: the first-choice `qwen4-35b-a3b` 3, the other Qwen4s 1, the big ones 0), and a request waits rather than unload a model that is still answering. Two models answering at the same moment share the memory bandwidth: two Qwen4s wrote about 115 tok/s each (alone 155), when castor still loaded them together.

## Measuring memory

A Halogen model's size is its GPU memory plus its weight files: Halogen locks the weights in RAM through the file cache, where `free` counts them as available although they can't be reclaimed, so measure with `mem_info_gtt_used` plus the files, not with `free`. llama-swap trusts the declared sizes and measures nothing: when a model's engine, checkpoint or context changes, or a model is added, measure it again and change its size in the same commit.

A model without a size counts as 0 and would load beside anything, so the fetcher's **Serve on castor** gives a new model the whole pool until it is measured. Two Halogen models share the llm container's network, so `halogen-ctl` gives each engine its own inner port (the API port plus 10000).

## Pollux

On pollux the pool is 90 GiB: with the always-on embedder, reranker and `qwen3.5-4b` loaded (8.6 GiB, and 2.6 more since the helper guesses with its MTP layer; declared as 0 so they are never unloaded to make room) and the chat page's services running, it has about 100 GiB available, and the pool leaves about 10 of them for those services to grow (Jupyter and the models' terminal may each take 16).

Measured on 2026-12-11: `qwen4-35b-a3b-pollux` 54 (on Halogen, as on castor; it replaced Qwen3.6, 33, that day), `qwen4-35b-pollux`, `qwen4-35b-pi-pollux` and `qwen4-35b-pi-uncensored-pollux` 54 each (the last two measured 2026-12-13), `gpt-oss-120b` 67, `qwen3.8-flash-next-uncensored` 73, and the image and video models at their peak while working, since `sd-server` and ComfyUI load their weights at the first job and need more while making one: `z-image-turbo` 14, `chroma-uncanny` 22, `ideogram-4.6` 22 (a 1536x1024 picture on ComfyUI; measured 2026-12-14), `qwen-image-2.1` 34 (on ComfyUI with its bf16 uncensored encoder, combining two pictures; measured 2026-12-12), `qwen-image-2.1-nsfw` 30, `qwen-image-edit` 34, `qwen-rapid-sfw` and `qwen-rapid-nsfw` 34 each, `minimax-h3` 46 (a 10 s video), `ltx-2.5` 44 (a 10 s video; measured 2026-12-14).

## Which models fit together

So Qwen4 stays loaded beside any one image model or beside Z-Image and UnCanny (or Ideogram) together, but a video model unloads it, and gpt-oss stays beside UnCanny, Ideogram or Z-Image. The image models load in seconds and are unloaded first (`evict_cost` 1, chat models 2-3); the video models cost the most (5), because llama-swap sees one as idle while it works (`gateway/videos.py` only checks on the job now and then) and unloading it loses the video.

See [live memory readings](../operations/status.md) and the [engine benchmarks](../knowledge/engines.md).
