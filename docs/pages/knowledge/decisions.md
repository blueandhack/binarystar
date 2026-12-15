# Design decisions

## Keep most requests on one box

A model that fits on one machine avoids the cost of sending data across the link. The second machine can handle another request at the same time. Reserve [cluster mode](../start/cluster.md#measured-performance) for models that need more memory than one box provides.

## Budget memory by model

GPU allocations and locked weight files compete with the OS for the same physical memory. Halogen’s locked weights can appear available in the file cache. The [memory budget](../architecture/memory.md) uses measurements from a working model. Recheck it when the engine, checkpoint or context changes.

## One 35B model at a time on castor

Until 2026-12-15 castor's pool (110 GiB) held two Qwen4s (54 each, 108): their GPU memory and locked weights, measured. Each also reads a 19 GiB lookup table (`*-ngram.hgn`) through the file cache, which wasn't counted, and castor keeps only 12 GiB outside the pool. On 2026-12-14, with `qwen4-35b-cyber` loaded beside another Qwen4, the kernel stalled compacting memory, Halogen stopped answering its health check, and Cyber wrote about 2 tokens in 200 s; it stayed slow until memory was freed. Alone it writes 151 tok/s on code.

Each Qwen4 on castor now counts as 60 (54 plus 6 for the part of the lookup table it reads), so two no longer fit and the second unloads the first; Flash-Next and MiniMax already took castor to themselves. Switching between two Qwen4s now costs a reload. Pollux keeps 54: its pool (90) never held two.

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
