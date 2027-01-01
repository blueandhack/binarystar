---
title: "DeepSeek V4.1 Flash benchmarks on two MS-S1 MAX PCs"
description: "Compare StrixFold over USB4 with hyukudan's Strix Halo engine and llama.cpp RPC over 10 GbE. See code and prose speeds, prompt processing and concurrent chats."
keywords: ["DeepSeek V4.1 Flash", "MINISFORUM MS-S1 MAX", "Strix Halo", "StrixFold", "llama.cpp RPC", "USB4", "10 GbE"]
---

# DeepSeek V4.1 Flash benchmarks on two MS-S1 MAX nodes {#deepseek-v41-flash-on-both-boxes}

DeepSeek V4.1 Flash (checkpoint 1214) is too big for one box, even at 2 to 3 bits a weight. Since 2026-12-29 [cluster mode](../start/cluster.md#deepseek-v41-flash) runs it on [StrixFold](#strixfold), over two USB4 cables: five times llama.cpp's speed on code, three times on prose. From 2026-12-18 until then it ran on [hyukudan's engine](https://github.com/hyukudan/strix-halo-engine-lab), with hyukudan's rot-lut S2 pack, which `CLUSTER_ENGINE=strix` still selects. This page records the tests behind it.

## Speed

Both [MS-S1 MAX nodes](../start/hardware.md) have an AMD Ryzen AI Max+ 395 and 128 GB of unified memory. The llama.cpp and hyukudan runs below use the direct 10 GbE link. The StrixFold row uses two USB4 cables, and hyukudan's own USB4 figures come from the model card. In this table and the sections up to [StrixFold](#strixfold), "cluster mode" means hyukudan's engine.

One request at a time, temperature 0, thinking off, unless the row says otherwise. Tokens per second while writing.

| Setup | Code | Prose | Edit | 4 chats at once, total |
|---|---|---|---|---|
| llama.cpp RPC, unsloth UD-IQ2_XXS (2026-12-16) | 15.6 | 15.5 | 15.6 | 33.5 |
| hyukudan's engine, DSpark as shipped (2026-12-18) | 56.9 | 29.7 | 53.0 | 49.2 |
| hyukudan's engine, no speculation | 24.5 | | | |
| hyukudan's engine with cluster mode's settings | 57.5 | | | about 56 (14 each, no speculation) |
| the same settings on engine commit `d34f3598fd` (2026-12-29) | 53.2 | 33.0 | 49.4 | about 54 (13.6 each, no speculation) |
| StrixFold `8e3dff795e`, two USB4 cables (2026-12-29) | 78.3 | 47.5 | | 97 |
| **StrixFold `37e6200ab2`, in use since 2026-12-31** | **76.0** | **46.8** | | **94** |
| hyukudan's figures, USB4 with GPU-direct (model card) | 50.1 | 38.6 | | 90 to 103 for 8 |

On real HumanEval answers with thinking on, one at a time, the engine averaged 42 tok/s. A 56,675-token prompt was read in 54 s (about 1,050 tok/s), and the answer found a code hidden in the middle of it.

Neither llama.cpp nor hyukudan's engine is held back by the link here. llama.cpp splits the layers in turn and sends about 5 MB/s. hyukudan's engine exchanges partial results every layer, but its plain step took about 41 ms over the 10 GbE link, against the 40 ms its source quotes for the pair over USB4. Over the two Thunderbolt 5 cables, as plain network ports, a round trip was slower than over 10 GbE: 0.26 ms against 0.14 ms for 20 KB, 0.06 against 0.04 ms for 56 bytes. Faster still would need hyukudan's USB4 stream driver, which needs a newer kernel or DKMS modules, the IOMMU on and Secure Boot keys. It was not tried.

Three more settings from the engine's docs were tried on 2026-12-19, each a full restart of the pair on top of cluster mode's settings: `--dspark-window expert:200` (the draft window priced by expert traffic, which its docs suggest for this 275+325 pack), `STRIX_DS41_BATCH_GRAPHS=1` with `STRIX_DS41_DSPARK_GRAPHS=1` (HIP graphs, experimental), and context lookup back on (no `STRIX_DS41_LOOKUP=0`). Every run, the baseline too, gave 55.6 to 55.9 tok/s on code, 30.1 to 30.4 on prose and 53.7 to 54.0 on the edit, whole answers end to end, and none of the settings showed in the log. The pair serves through its cohort route, which these settings may not reach; with `--slots 1` it still takes that route (window 8, 7 drafts), at the same speed: 56.0 code, 30.4 prose, 54.0 edit, and 55.7, 30.2 and 53.8 with all three settings on. On code this is already above the card's 50.1 over USB4; the card's prose figure, 38.6, is the one place where the USB4 transport would show.

## Quality

The [thinking test](thinkingcap.md#thinking-test) set: 120 MMLU-Pro questions and 60 HumanEval tasks, thinking on, temperature 1.0 and top_p 1.0 (DeepSeek's recommendation), seed 1234, up to 32,768 tokens, four at a time.

| | llama.cpp (2026-12-17) | hyukudan's engine, DSpark as shipped (2026-12-18) | Cluster mode as shipped (2026-12-18) |
|---|---|---|---|
| MMLU-Pro right | 98 of 120 | 97 of 120 | 100 of 120 |
| MMLU-Pro tokens, mean / median | 1,700 / 368 | 1,675 / 428 | 1,673 / 474 |
| HumanEval passed | 60 of 60 | 54 of 60 | 60 of 60 at temperature 0 (the [stray-token check](#the-stray-tokens)) |
| Time | about 2 h 20 min for the set | 75 min for the set | 63 min for MMLU-Pro |

The middle column is the engine with DSpark drafting for several requests at once. The last is cluster mode with `cluster/deepseek.sh`'s settings, reached through port 8081, with MMLU-Pro rerun alone. In that rerun it got right every question the middle run did, and 3 more. Against llama.cpp: 96 right on both, 4 only in cluster mode, 2 only on llama.cpp. None of its 120 answers had a stray token, none was cut off, and each ended with a letter. For comparison, stock Qwen4 got 100, Swift 97 and ThinkingCap 97 on the same set. All six HumanEval failures of the middle run were right code with a stray token inside, such as `n % divisor == bleh FU(0)` or `for ch in s统计数据`.

## The stray tokens

HumanEval at temperature 0, four at a time unless noted, on engine commit `aeed68ca18`:

| Run | Passed | Answers with stray tokens |
|---|---|---|
| turbo + DSpark | 52 of 60 | 8 |
| turbo + DSpark, temperature 1 with top_p 0.95 and min_p 0.01 | 50 of 60 | 7 |
| exact profile (`STRIX_HYBRID_ROT_LUT_EXACT_OPT_IN=1`) + DSpark | 12 of 19, stopped | 6 of 19 |
| turbo + DSpark, `STRIX_DS41_COMPRESS_RING=0` | stopped | 2 of 20 |
| the same server, one request at a time | | 0 of 20 |
| turbo, `--no-dspark --no-mtp` | 60 of 60 | 0 |
| turbo + DSpark, `--dspark-max-inflight 1`, `STRIX_DS41_LOOKUP=0` | 60 of 60 | 0 |

Which problems fail changes from run to run, even at temperature 0. Examples: `Empty sum should be equal to<｜box｜> 0`, `def rescale_to_unit国营彩票? Wait no.`, `name 'rettourd' is not defined`.

So it is neither sampling nor the pack nor the turbo profile. It happens only when two or more requests are drafting in the same step. One request with DSpark is clean, and so are four requests without speculation, each of which adds one row a step. `--dspark-max-inflight 1` makes the engine draft only while one request is in flight, and take plain steps when more are. Cluster mode runs with it (cluster/deepseek.sh). `STRIX_DS41_LOOKUP=0` turns off the other drafter, which copies from the conversation. It was set in the same test, so whether it is needed is not known. Reported upstream as [hyukudan/strix-halo-engine-lab#1590](https://github.com/hyukudan/strix-halo-engine-lab/issues/1590). Commit `d34f3598fd` passed the check without the two settings once, but [that doesn't settle it](#engine-update-2026-12-29).

## Engine update, 2026-12-29 {#engine-update-2026-12-29}

Cluster mode moved from engine commit `aeed68ca18` to `d34f3598fd`, about 2,100 commits later. Both were tested the same morning with cluster mode's settings. HumanEval ran at temperature 0, thinking on, four at a time.

| | `aeed68ca18` | `d34f3598fd` | `d34f3598fd`, drafting for up to 8 chats |
|---|---|---|---|
| Code / prose / edit, tok/s | 55.8 / 30.2 / 53.8 | 53.2 / 33.0 / 49.4 | |
| A cached chat gains about 10,000 tokens | the pair stopped | right answer, 17 s | |
| A cached chat gains about 22,000 tokens | | right answer, 38 s | |
| HumanEval | 60 of 60 (2026-12-18) | 60 of 60 | 60 of 60 |
| Speed per chat, four at a time | 14.0 (2026-12-18) | 13.6 | 15.5 |

- **The crash** is the reason for the move. On the old commit, a chat with a cached start that then gained more than one 4,096-token prompt piece, such as a pasted file, stopped both halves with `rows outside 1..max_rows or positions beyond max_positions` ([#1589](https://github.com/hyukudan/strix-halo-engine-lab/issues/1589)). The new commit reads the rest in pieces.
- **Arithmetic.** The new commit also corrects where a small constant enters the normalisation in DeepSeek's residual connections ([#1592](https://github.com/hyukudan/strix-halo-engine-lab/issues/1592)), so its answers differ from the old commit's. The prose and edit replies had different lengths on the two commits, which makes those two speeds a rough comparison.
- **Stray tokens.** Without the two settings (`--dspark-max-inflight 8`, lookup allowed), all 60 answers were the same as with them, and none had a stray token. The upstream issue is still open and no commit names it. The old commit wrote 19.6 tok/s per chat in the run that failed, against 15.5 here, so the new one may only draft less often with several chats. The two settings stay: they cost about 12% with four chats.
- **Not rerun:** MMLU-Pro. The [quality table](#quality) is the old commit's.

## StrixFold, 2026-12-29 {#strixfold}

[StrixFold](https://github.com/akamotaco/StrixFoldQ) (commit `9b6c2af99a`) splits every layer between the boxes over two USB4 cables, with the stock `thunderbolt-net` driver. The weights are AdrienBrault's FITQ2 build of checkpoint 1214 at 3.25 bits. Tokens per second, one chat, temperature 0, thinking off:

| | Code | Prose | Edit |
|---|---|---|---|
| Two USB4 cables | 72 | 43 | 62 |
| The 10 GbE link and one cable | 67 | 41 | 59 |
| The 10 GbE link only | 60 | 38 | 54 |
| Two USB4 cables, with the no-refusals add-on | 73 | 45 | 66 |
| hyukudan's engine, 10 GbE | 53 | 33 | 49 |

- **Quality.** HumanEval: 60 of 60, with and without the add-on. Of 24 borderline requests, the stock model refused 7 and hedged on 1; with the add-on it refused none.
- **Several chats.** Four at once wrote 91 tok/s together. While one chat's long prompt is read, the others can drop to about 5 tok/s.
- **Long prompts.** 120,686 tokens were read in 82 s, and the answer found all 3 codes hidden in them. A follow-up started after 1.9 s.
- **An hour of mixed work, cables in the front ports** (stock model, 1 to 4 chats: coding, tool calls, long prompts, prose): 901 of 901 tasks finished, 386 of 386 HumanEval answers were right, no cable dropped, and 0.01% of the packets were lost. Free memory on pollux fell from 5.9 to 3.2 GiB, and was flat for the last 10 minutes.
- **The same in the rear ports:** a cable dropped for 2 seconds after 36 minutes, which stopped both halves, and 1.8% of the packets were lost.
- **A kernel crash.** Setting a cable's interface down and up during a reply (rear ports) stopped both halves, and 22 s later castor's kernel, 7.0.0-56, panicked in `thunderbolt-net` (`tbnet_poll`, after `list_del corruption`). Linux 7.3 changes the order in which that driver shuts a link down, which may fix it; we haven't tested that. Never set these interfaces down with a cable in.
- **Memory.** Each half holds about 110 of the 114 GiB. StrixFold wants 6 GiB free after loading, and pollux had 5.2 until `kho=off` on the kernel command line gave back the memory that kexec handover reserves.
- **Through cluster mode**, the same evening, with the add-on: ready 41 s after the switch, off in about a second. Through the gateway it wrote code at 74 tok/s and prose at 45, and four chats together 99. With pollux's half killed during a reply, that reply failed and the pair answered again after 43 s. A real cable drop hasn't been tested with the automatic restart.
- **Tried for more speed**, the same evening. Kept: `DECODE_FP16_GATHER=draft` and `ATTN_SPLITS_PAR4=draft`, about 1% (code 74.0 to 74.8 tok/s) with the same text. No gain: the CPU's `performance` setting (under 1%, for about 25 W more per box and 15 °C hotter), cable packets of 1,500 bytes instead of 65,520, `net.core.busy_read=50` (the engine already polls the cables), and Linux 7.3.
- **A newer version, `8e3dff795e`**, the same evening, replaced `9b6c2af99a` in cluster mode: code 74.8 to 78.3 tok/s, prose 45.0 to 47.5, an edit 79.9 to 83.0, four chats together 93 to 97, with identical text in the three answers compared. It read 120,686 tokens in 74 s (82 s before) and got 93 of 93 mixed tasks (HumanEval 32 of 32) and 25 of 25 tool tests right in about 8 minutes. pollux's free memory went no lower than 4.3 GiB. With one half killed, the pair answered again after 49 s.
- **Pictures**, 2026-12-30, with the add-on. Castor's half reads them and holds 0.6 GB more. A photo, a receipt, a chart, four pictures in one message, a follow-up about an earlier picture and a tool call from a receipt were all read right; one picture's answer began after 0.6 to 1.2 s. Text kept its speed (code 77, prose 47, an edit 83, four chats 96) and its exact words in the three answers compared. In 6 minutes of mixed work with picture chats beside it, 74 of 74 tasks were right (HumanEval 24 of 24), and pollux's free memory went from 6.9 to 6.4 GB.
- **Version `37e6200ab2`**, 2026-12-31, replaced `8e3dff795e` for its bug and memory-leak fixes, not for speed. The two in turn, the same test: code 77.7 and 76.0 tok/s, prose 47.4 and 46.8, an edit 95.4 and 95.0, four chats together 93 and 94, a 79,220-token prompt read in 51 s by both. Tool tests 25 of 25 and HumanEval 32 of 32 on both. The prose was identical; the code and edit answers differed by a few words in one comment. The faster reading its notes promise doesn't show here. Pictures work, and it was ready 44 s after the switch. In 5 minutes of mixed work, 70 of 70 tasks were right (HumanEval 24 of 24), and pollux's free memory stayed above 7.1 GB.
- **1M context**, 2027-01-01 (131,000 before), with position tables for 1,048,576 tokens. It takes about 0.7 GB more per box. Short chats kept their speed: code 77.9 tok/s, prose 47.6. Ten codes hidden in real source code, asked for at the end:

    | Prompt tokens | Found | First word | Writing, tok/s |
    |---:|---:|---:|---:|
    | 102,000 | 10 of 10 | 62 s | 63 |
    | 230,000 | 10 of 10 | 151 s | 66 |
    | 432,000 | 10 of 10 | 290 s | 64 |
    | 850,000 | 10 of 10 | 590 s | 62 |
    | 967,526 | 10 of 10 | 669 s | 52 |
    | 967,525, other codes | 9 of 10 | 677 s | 56 |

    Follow-ups at 967,000 tokens started after 1.3 to 1.4 s and were right. Free memory stayed above 7.9 GB on castor and 5.9 GB on pollux.
- **Short chats during a long read**, the same day. By default every other chat waits for the whole prompt: a one-word question sent a minute into the 967,526 tokens waited 609 s. With `FILL_CUT_IN=8192` it took 1 s, and a 4,703-token prompt 4 s, but they wrote 1.6 to 3.4 tok/s until the read was done; a 15,616-token prompt still waited 4.5 minutes for the end of it. The long read took 3 to 4% longer with six such requests, and its answers, right and wrong, were identical with and without them.
- **Pillow 13.0.0**, 2026-12-31, replaced 12.3.0, which has published security problems, for opening chat pictures. JPEG, PNG, WebP and GIF pictures were read right, and a cut-off JPEG was refused with a clear error. The engine ignores a JPEG's rotation tag (both versions decode it the same), so a phone photo sent straight to the API can arrive sideways.
- **Linux 7.3 doesn't fix a cable link switched off and on.** 7.0 crashed castor; 7.3 kept running, but that cable stayed dead until both boxes restarted.
- **Preparing the model.** The build's own `chat_template.jinja` doesn't compile in the engine; use StrixFold's `assets/chat_template.jinja`, which rendered the same prompts in 10 of 10 cases.

## Running it

These notes are for hyukudan's engine.


- **Launch.** The model card's launch line fails at load with `slim target requires a routed overlay`. The slim base needs `STRIX_HYBRID_ROT_LUT_ROUTED=auto`, and its checkpoint and pack ids in `STRIX_HYBRID_ROT_LUT_CHECKPOINT` and `STRIX_HYBRID_ROT_LUT_PACK_ID`. Those are the GGUF's `deepseek41.slim.checkpoint` and `deepseek41.slim.pack`, which `strix-inspect-gguf` doesn't show. Plain `--profile exact` refuses the pack, and so it fails the same way.
- **Memory.** Each half holds about 105 GiB of GPU memory once loaded, and 112 of the 114 GiB limit once it has warmed up and served (112.1 GiB on each box in the memory view on 2026-12-18), with 10 to 15 GiB of RAM left. Nothing else fits beside it. The drafter is split between the boxes, about 5.3 GiB each. A whole drafter on one box (`--dspark-ranks 1`), or on each box drafting alone (`STRIX_DS41_DSPARK_COOP=0`), runs out of memory at load.
- **Load.** About 10 minutes from the start of both halves to ready (592 s in the end-to-end test through `cluster/deepseek.sh`), most of it reading 421 GB from disk. That test then wrote 719 tokens of code at 56.9 tok/s and answered through the gateway's `cluster` model. Through the hub's Cluster row, the same day: ready after 599 s; off in about 2 s, with both boxes' llama-swap answering again, and Everyday's first load after it 26 s.
- **Transport.** Plain TCP over the 10 GbE link (`tcp-listen` / `tcp-connect`): no kernel module, IOMMU change or kernel upgrade.

## Other builds

On 2026-12-18, every DeepSeek build for this engine was hyukudan's:

- **1214 K2+K1, 74 GiB.** It would fit one box, but its card says to hold off downloading: a repetition bug, with a re-quantization under way. It is also a lower-fidelity tier than S2.
- **1017 Q2 with the U6 dense overlay.** This is the engine's earlier production setup, on the older checkpoint, and it uses DSpark too.
- **The 1017 trellis packs.** They need a separate `strix-trellis` library.

Outside this engine, Harsha001's one-box 1214 build (`IQ1_S_ROCMIQ-E312`, 312 of 384 experts, on the ROCmFPX fork of llama.cpp with Vulkan) was retested on castor on 2026-12-19, after its author changed the start command to `-lm dio -lzm on` (the first try, with `-lm mmap`, filled the RAM and hung the GPU driver). It loaded in 46 s with 100 GiB on the GPU and wrote 18.4 tok/s. Per token, about 37 of 56 ms went to the Q8_0 dense weights, read at about 215 GB/s; a copy with those in Q5_K (the output head in Q6_K, experts unchanged) wrote 21.3 tok/s, with a perplexity within 0.1% of the original's on 22,000 tokens. Its DSpark drafter was slower on prose, so it stays a test: a third of the pair's speed. On 2026-12-20 the author shipped that Q5_K mix as the build's main file, and it wrote 22.9 tok/s on code and prose. The drafter still cost speed: 19.3 tok/s on code and 16.1 on prose at its default of 3 drafted tokens (2.0 tokens per pass on code), and 15.2 and 13.1 at the author's `--spec-draft-n-max 5 --spec-draft-p-min 0.4`, where a 0.4 or 0.5 cut-off barely reduced the drafts on code. A profile of that file gave 45 ms per token: 25.9 for the dense weights, 10.1 for the experts and 9 for about 2,750 small operations, with no idle time between them. Fewer active experts (5 or 4 of the 6) gained 3.5% and 8% but more than doubled the KL divergence from the original, which perplexity alone hid. Dense weights in Q4_K with the author's imatrix and the router in F16, made from the original Q8_0 file, wrote 25.4 tok/s (+10%), with a mean KL divergence of 0.025 against 0.009 for the Q5_K file. Split over both boxes with llama.cpp RPC on the 10 GbE link (half the layers on each), that file wrote 20.9 tok/s: the halves run one after the other, so a second box adds a network trip per token and no speed. Cluster mode, rerun the same day, gave 55.8 tok/s on code, 30.3 on prose and 53.8 on the edit, as before.
