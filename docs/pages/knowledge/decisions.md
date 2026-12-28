---
title: "Design decisions for a two-node inference lab"
description: "Learn why most requests use one machine, how the lab budgets unified memory and what the lab measured before changing engines."
---

# Design decisions

## Keep most requests on one box

A model that fits on one machine avoids the cost of sending data across the link. The second machine can handle another request at the same time. Reserve [cluster mode](../start/cluster.md#measured-performance) for models that need more memory than one box provides.

## Budget memory by model

GPU allocations and locked weight files compete with the OS for the same physical memory. Halogen’s locked weights can appear available in the file cache. The [memory budget](../architecture/memory.md) uses measurements from a working model. Recheck it when the engine, checkpoint or context changes.

## Two Qwen4s on castor with an 8-bit context

Until 2026-12-15 castor's pool (110 GiB) held two Qwen4s at full precision (54 each, 108): their GPU memory and locked weights, measured. Each also reads a 19 GiB lookup table (`*-ngram.hgn`) through the file cache, which wasn't counted, and castor keeps only 12 GiB outside the pool. On 2026-12-14, with `qwen4-35b-cyber` loaded beside another Qwen4, the kernel stalled compacting memory, Halogen stopped answering its health check, and Cyber wrote about 2 tokens in 200 s; it stayed slow until memory was freed. Alone it writes 151 tok/s on code. For a few hours on 2026-12-15 each Qwen4 counted as 60, so only one loaded at a time.

Most of a Qwen4's memory is its context pool: 1M positions, reserved at load and shared by its 8 chats, 24.7 GiB at full precision. Halogen's `HALOGEN_KV8=1` stores it at 8 bits, 14.1 GiB. Tested on castor on 2026-12-15 with `qwen4-35b-cyber`, each setting alone:

| | Full precision | 8-bit context |
|---|---|---|
| Memory (Halogen's count) | 53.0 GiB | 42.4 GiB |
| Code, tok/s | 153-168 | 172-186 |
| Reading a 1,046,291-token prompt, tok/s | 2,815 | 3,325 |
| Four codes hidden in Python source, 26k to 1,046,291 tokens | 16 of 16 | 16 of 16 |
| A value chained through six definitions spread over 106k and 387k tokens | 6 of 6 | 6 of 6 |
| 40 multi-step word problems | 40, 39, 37 (three runs) | 38 |

The word problems both settings missed were the same ones. Then the old failure case, with the everyday model at full precision (53.0) and Cyber at 8 bits (42.4) loaded together, for 5 minutes with four chats on each and three 400k-token prompts on each: no compaction stall, memory pressure at 0, every answer right. Chats wrote 46 and 40 tok/s each (one model alone with four chats: 71), about 100 with one chat on each. While a model reads a 400k-token prompt, its other chats slow to about 3 tok/s.

So all five Qwen4s on castor run with the 8-bit context (`kv8` in `castor.yaml`), 44 GiB each: two stay loaded together (88), three (132) don't fit. ThinkingCap and Everyday (code), added later, do the same. Pollux's pool (90) can't hold two at full precision, so it kept the full-precision context until the test below.

## Everyday beside a video on pollux

Since 2026-12-25 pollux's Everyday also keeps its context at 8 bits. Tested that day on Halogen 0.24.2, six loads of each setting (two for the document):

| | Full precision | 8-bit context |
|---|---|---|
| GPU memory | 35.5 GiB | 24.9 GiB |
| Code (2 prompts), tok/s | 149-173 | 136-171 |
| English prose, tok/s | 83-105 | 90-111 |
| Chinese, tok/s | 75-95 | 76-95 |
| Whole-file edit, tok/s (every one exact) | 256 | 251 |
| Reading a 104k-token document, tok/s | 4,396-4,587 | 4,495-4,646 |

So the speed is about the same here; castor's gain above did not repeat. The replies differ a little in wording. What it buys is room: at 54 GiB Everyday was unloaded whenever a large video model loaded, and at 44 it stays. With four chats running without a pause, LTX-2.5 made 10 s videos in 166 and 194 s, and MiniMax H3 a 10 s one in 203 s and a 5 s one at 864x480 in 162 s: no chat failed, no memory pressure, a 104k-token document still read at about 4,400 tok/s once the video was done. During a video each chat wrote about 30-40 tok/s, and the slowest 3-4.

Accuracy was tested the same day with [ThinkingCap's set](thinkingcap.md#thinking-test): 120 MMLU-Pro questions and 60 HumanEval tasks, thinking on, temperature 0.6, top_p 0.95, top_k 20, up to 32,768 tokens, four at a time, in three rounds with a different seed each. Nothing was cut off.

| Right | Full precision | 8-bit context |
|---|---|---|
| Round 1, of 180 | 160 | 153 |
| Round 2 | 158 | 159 |
| Round 3 | 153 | 160 |
| MMLU-Pro, all rounds, of 360 | 296 | 298 |
| HumanEval, all rounds, of 180 | 175 | 174 |
| All, of 540 | 471 | 472 |
| Tokens written, all rounds | 428,077 | 429,977 |
| Four codes hidden in an 888,212-token document | 4 of 4 | 4 of 4 |

So no loss shows, though a very small one can't be ruled out. Round 1 alone looked like one: all seven questions the two disagreed on went to full precision. Round 3 went the other way, so repeat a test like this with new seeds before trusting a gap of a few questions.

The other Qwen4s on pollux keep full precision; they were not tested.

## Separate NAS monitoring

A stalled NFS mount once stopped local metrics for an hour. A [dedicated exporter](../operations/monitoring.md#exporters) now collects NAS data so local GPU and download readings can continue during an outage.

## Test the workload before changing engines

Writing new code, copying an existing file and reading a long prompt stress different parts of the engine. The [engine comparison](engines.md) records throughput and correctness. In the [edit tests](edits.md), returning just the changed text saved more time than tuning a full rewrite.

## Move the VPN tools to a spare tunnel

Until 2026-12-14 each tool ran inside its own Gluetun container, and a move reconnected that tunnel: the tool reached nothing until the new server answered. The rotate log of the three days before put that at 5.4 s for most moves, 10–35 s when the first server was in a city already taken, and once 60 s. Waiting for 10 idle seconds first didn't help a busy agent, and a tool that never went idle was moved anyway after an hour, cutting what was in flight.

Now four tunnels serve three tools, and a move first connects the spare, then changes the tool's route (see the [VPN guide](../guides/vpn.md#the-tools-move)). Tested on pollux on 2026-12-14 in a separate compose project, with one request every 0.25 s through the tool, each with its own DNS lookup and TLS connection:

| | Requests | Failed |
|---|---|---|
| Reconnect the tunnel in use (the old move) | 10 | 5, over 17 s |
| Switch to the spare | 97 | 0 |
| Reconnect the old tunnel, now the spare | 62 | 0 |

A 6 MB download (60 s at 100 KB/s) that started before the switch finished whole on the old tunnel, and so did a longer one under `host/vpn.py rotate` itself. Stopping the tunnel in use failed requests rather than sending them home: the home address never appeared. Gluetun keeps its forwarding rules (`gateway/gluetun-router-rules.txt`) across its own reconnects.

NordVPN took at most five connections at once from the one key: with seven, two never connected until two others stopped. A tunnel that reconnects while all five are in use is refused by server after server for about five minutes (290 s in one test, against 11 s with one free), so the lab uses four and leaves one free.

## Send walled sites through a private exit

On 2026-12-19 a WireGuard server of the owner's (a VPS) joined the four NordVPN tunnels as a fifth, for the sites that wall off NordVPN addresses (see the [VPN guide](../guides/vpn.md#the-private-exit)). The question was how traffic should choose between them. Four ways were weighed:

| Way | Why not, or why |
|---|---|
| One tool on the VPS (the models' terminal, with its browser) | That tool's code downloads would come from the one clean address too, and the browser shares its network with the code runners |
| Switch only on a wall, for the rest of a session | A site sees the address change between sign-ins, which is what sets off new-device checks |
| An exit argument on every fetch, the model choosing each time | The least predictable, and every tool would need it |
| **A list of sites, which the models add to when walled off** | A listed site always sees one address, whichever tool reaches it; everything else keeps NordVPN's rotation; you can see and edit the list |

The routing is per connection, like the moves: dnsmasq adds a listed site's addresses to an ipset, and a mangle rule gives new connections to them the private tunnel's mark. Tested on pollux the same day: an IP echo site added through `use_private_exit` (as Open WebUI calls it) answered with the VPS address from both the code network and the page-reading network within 7 s, while another echo site kept answering with the NordVPN exit. With `tunnel-private` stopped, the listed site got no answer at all, and the other still worked. Removing the site put it back on NordVPN. The hub refused writes from Playwright's network and writes sent as `text/plain`.

## Transcribe speech with Cohere Transcribe 2

Until 2026-12-14 the chat page's microphone went to Whisper `large-v3-turbo` inside Open WebUI (faster-whisper on the CPU, int8, beam size 5, voice-activity filter, language detected). Cohere Transcribe 2 (Q8_0, 2.35 GB, MIT-licensed [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) 0.6.0) replaced it after both transcribed the same 420 clips on pollux (62 min): 120 each from LibriSpeech test-clean and test-other, 60 each from FLEURS English, Spanish and Mandarin. Both were scored after Whisper's English text normalizer, Mandarin by character.

| Error rate | Whisper large-v3-turbo | Cohere Transcribe 2 |
|---|---|---|
| LibriSpeech clean | 2.28% | 1.55% |
| LibriSpeech other | 4.16% | 2.95% |
| FLEURS English | 7.60% | 5.25% |
| FLEURS Spanish | 3.02% | 2.16% |
| FLEURS Mandarin (characters) | 5.40% | 3.94% |
| All | 4.27% | 3.02% |
| Time per clip, 8.9 s on average, CPU | 4.5 s (1.9× realtime) | 0.5 s (17.8× realtime) |

On the GPU (Vulkan) Cohere wrote the same text in 0.16 s a clip (56× realtime), but the lab runs it on the CPU, so it takes neither GPU memory nor a llama-swap slot. Without a language it detected Mandarin, Spanish and English itself. It knows 14 languages (English, French, German, Italian, Spanish, Portuguese, Greek, Dutch, Polish, Chinese, Japanese, Korean, Vietnamese, Arabic) against Whisper's 99: speech in any other comes out wrong. To go back, set `audio.stt.engine` to `""` in `gateway/webui-models.py`, which turns Whisper on again.

## Record the next decision

Keep the choice and its reason here. Link to a dated test with the box, model, engine version, settings, task, result and known limitations. Put current instructions in the relevant guide and keep proposed tests in [experiments](experiments.md).
