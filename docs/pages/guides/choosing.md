# Choosing a model

The chat page's menu (since 2026-12-13) lists six models by what they are for, and each name starts with when to pick it:

| Menu entry | Id | Pick it when |
|---|---|---|
| Everyday: Qwen4 35B | `qwen4-35b-a3b` | First, for nearly anything: chat, code, agents, pictures and files you attach, documents up to 1M tokens. The fastest. Since 2026-12-14 it is [Swift-Qwen4](../knowledge/swift.md), Qwen4 tuned to think less. |
| Think harder: Qwen3.8 Flash-Next | `qwen3.8-flash-next` | Everyday got a hard problem wrong. The first answer waits ~45 s while it loads. |
| Second opinion: gpt-oss 120B | `gpt-oss-120b` | To check an answer with a different model family. |
| No refusals: Qwen4 35B | `qwen4-35b` | Everyday refused or hedged (see [Uncensored models](../knowledge/uncensored.md)). |
| No refusals, think harder: Qwen3.8 Flash-Next | `qwen3.8-flash-next-uncensored` | Both. Keep prompts short. |
| Security work: Qwen4 35B Cyber | `qwen4-35b-cyber` | Authorized red-teaming, exploits, threat intel. |

Then the blind comparison (`arena`). The menu's filter (**All**, at the top of the list) narrows it to **Everyday**, **No refusals** or **Specialists** (`TAGS` in `gateway/webui-models.py`). The other chat models are hidden from the menu (`MORE` there) but still answer through the API, and an admin can show any of them again under Admin → Settings → Models: the pollux copies, the Pi-tuned Qwen4s (for Pi in the models' terminal, which has its own list), `qwen3.8-flash-next-1m` (`qwen4-35b-a3b` takes 1M too and reads long prompts faster), `minimax-m2.5` and `cluster`.

The chat page no longer needs the pollux copies because the gateway picks the box: `qwen4-35b-a3b` and `qwen4-35b` are each served by castor and by pollux's copy, and LiteLLM's least-busy routing (`gateway/litellm.yaml`) sends a request to castor, or to pollux while castor's copy is already answering one.

A chat that moves to the other box reads its history there once (about 4,000 tokens a second). `make webui-models` applies `MORE` again only when `MENU_VERSION` goes up, so a model shown or hidden in the admin page stays that way until then.

## Which model is which

In an app, the model is its id (`"model": "qwen4-35b-a3b"`); `GET http://pollux:4000/v1/models` with the app's key lists them all. The hub's **Models** section shows every id beside its name, what it is for, its context and whether it is loaded, with a button to copy the id.

The names and one-line descriptions live in the llama-swap configs (`name`, `description` in `llm/config/*.yaml`), so llama-swap's page, the hub and the chat page all show the same ones. `make gateway` (or `make webui-models` after a change) copies them into Open WebUI with each box's mark as the model's icon (`assets/logo/model-icons`), sorts and trims the menu (see [Choosing a model](choosing.md)), makes `qwen4-35b-a3b` the default for new chats unless another default was already chosen, and hides the embedding, reranking and helper models from the menu.

It works through Open WebUI's own code in its container, so it needs one signed-up user. The API ids do not change. Open WebUI shows itself as "Binary Star (Open WebUI)", dressed as the hub's printed sheet, with the Binary Star favicon (`gateway/open-webui/brand/`, built into the image by `make gateway`).

`custom.css` there gives it the hub's paper and carbon ink, square corners, 1px ink rules where Open WebUI draws shadows, ink where it uses blue or green (red stays for faults), mono uppercase labels, and heavy uppercase heads for the new-chat greeting and the settings groups, in light and dark.

It works mostly through Open WebUI's own theme variables (the two colours it mixes every grey from, Tailwind's radii, shadows and colours) and otherwise through ids and aria labels, so an Open WebUI update should rarely break it; anyone who picks their own colours under Settings → General → Colors keeps them.

The loading screen shows the Binary Star mark (`splash.svg`, `splash-dark.svg`): the intro's lock-in, cut to a second, then a slow pulse from castor's ring until the page is ready. Open WebUI's logo and install icon stay; its license allows changing its branding only on a deployment used by at most 50 people, which this is.

`WEBUI_SECRET_KEY` in `.env` keeps everyone signed in when the container is recreated.

See [chat settings](chat.md) or [Pi in the terminal](terminal.md).
