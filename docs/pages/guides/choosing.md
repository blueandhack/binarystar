---
title: "Choose a local LLM for chat, coding and vision"
description: "Compare Qwen4 35B, Mistral 5 Nano, Qwen3.8 Flash-Next and gpt-oss-120b. Match Open WebUI names to API IDs and see which machine answers."
keywords: ["Swift-Qwen4", "Qwen4 35B", "Mistral 5 Nano", "Qwen3.8 Flash-Next", "gpt-oss-120b", "Open WebUI"]
---

# Choosing a local LLM for chat, coding or vision {#choosing-a-model}

After [Phase 2](../start/two-nodes.md), the chat menu offers the models below and a [blind comparison](chat.md#compare-models). On a fresh installation, start with **Second opinion** until the [additional checkpoints](../start/two-nodes.md#model-downloads) are in place. Phase 1 has its own [three starter models](../start/one-box.md#check-the-first-reply).

| Menu entry | API ID | When to use it |
|---|---|---|
| Everyday: Qwen4 35B | `qwen4-35b-a3b` | Chat, code, agents and pictures. [Swift-Qwen4](../knowledge/swift.md) has a 1M-token context shared across active chats on that copy. |
| Everyday (code): Qwen4 35B | `qwen4-35b-code` | Writing code and editing files: Everyday with a [faster drafter](../knowledge/block-drafter.md) for them. The same answers; slower in Chinese. |
| Shorter thinking: Qwen4 35B ThinkingCap | `qwen4-35b-thinkingcap` | On trial: Everyday tuned to stop thinking sooner. Try it where Everyday thinks long; same accuracy in [our tests](../knowledge/thinkingcap.md). |
| Think harder: Qwen3.8 Flash-Next | `qwen3.8-flash-next` | Everyday got a hard problem wrong. The first answer waits ~45 s while it loads. |
| Careful: Mistral 5 Nano 95B | `nemochonk-nano-95b` | A careful answer without [cluster mode](../knowledge/deepseek.md): as accurate as DeepSeek in [our test](../knowledge/nemochonk.md), at ~43 tok/s. It always thinks a little and longer than Everyday. Reads images, 256k context. |
| Second opinion: gpt-oss 120B | `gpt-oss-120b` | To check an answer with a different model family. |
| No refusals: Qwen4 35B | `qwen4-35b` | Everyday refused or hedged (see [Uncensored models](../knowledge/uncensored.md)). |
| No refusals, think harder: Qwen3.8 Flash-Next | `qwen3.8-flash-next-uncensored` | A second attempt after a refusal on a difficult question. Keep prompts short. |
| Fewer refusals, careful: Mistral 5 Nano 95B | `nemochonk-nano-95b-uncensored` | Admins only. [Unbound](../knowledge/nemochonk.md#unbound): Careful with most refusals removed, though it still steers away from some requests. |
| Security work: Qwen4 35B Cyber | `qwen4-35b-cyber` | Authorized red-teaming, exploits, threat intel. |

Tap **All** to filter by **Everyday**, **No refusals** or **Specialists**. Admins can show additional models under **Settings → Admin → Models**. These include the pollux copies, [Pi variants](terminal.md#pi), `qwen3.8-flash-next-1m`, `minimax-m2.5` and `cluster`. Hiding a menu entry leaves its API route available.

## Which box answers

LiteLLM compares the number of requests already running on each copy of `qwen4-35b-a3b`, `qwen4-35b-code` or `qwen4-35b`. A tie goes to castor. If one box's model server is stopped, its requests go to the other box, so these three keep answering; the first answer may wait for the model to load there. Models that only one box has can't answer until it is back: the chat menu shows them in gray with the reason, such as "castor is off". When a chat changes boxes, the new copy reads its history once, at about 4,000 tokens per second.

Use `qwen4-35b-a3b-pollux`, `qwen4-35b-code-pollux` or `qwen4-35b-pollux` to stay on pollux. The Pi models have separate IDs on each box. [Cluster mode](../start/cluster.md) must be running for `cluster` to answer.

## Which model is which

See [model credits and resources](../reference/model-credits.md#chat-and-coding) for the original model cards, fine-tunes and conversions behind each API ID.

In an app, the model is its id (`"model": "qwen4-35b-a3b"`); `GET http://pollux:4000/v1/models` with the app's key lists them all. The hub’s **Connect** page shows every id beside its name, what it is for, its context and whether it is loaded, with a button to copy the id.

The names and one-line descriptions live in the llama-swap configs (`name`, `description` in `llm/config/*.yaml`), so llama-swap's page, the hub and the chat page all show the same ones. `make gateway` (or `make webui-models` after a change) copies them into Open WebUI with each box's mark as the model's icon (`gateway/open-webui/brand/model-icons`), sorts the menu, makes `qwen4-35b-a3b` the default for new chats unless another default was already chosen, and hides the embedding, reranking and helper models from the menu.

The script needs one signed-up user. It applies initial visibility to new entries and resets visibility when `MENU_VERSION` increases. Between versions, changes you make in the admin page persist. Open WebUI shows itself as "Binary Star (Open WebUI)", dressed as the hub's printed sheet, with the Binary Star favicon (`gateway/open-webui/brand/`, built into the image by `make gateway`).

`custom.css` there gives it the hub's paper and carbon ink, square corners, 1px ink rules where Open WebUI draws shadows, ink where it uses blue or green (red stays for faults), mono uppercase labels, and heavy uppercase heads for the new-chat greeting and the settings groups, in light and dark.

It works mostly through Open WebUI's own theme variables (the two colours it mixes every grey from, Tailwind's radii, shadows and colours) and otherwise through ids and aria labels, so an Open WebUI update should rarely break it; anyone who picks their own colours under Settings → General → Colors keeps them.

The loading screen shows the Binary Star mark (`splash.svg`, `splash-dark.svg`): the intro's lock-in, cut to a second, then a slow pulse from castor's ring until the page is ready. Open WebUI's logo and install icon stay; its license allows changing its branding only on a deployment used by at most 50 people, which this is.

`WEBUI_SECRET_KEY` in `.env` keeps everyone signed in when the container is recreated.

See [chat settings](chat.md) or [Pi in the terminal](terminal.md).
