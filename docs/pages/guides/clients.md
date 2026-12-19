---
title: "Connect coding agents to a local LiteLLM API"
description: "Use a local OpenAI-compatible endpoint with Pi, Claude Code, Codex CLI and other coding agents. Create an app key and test a chat request."
---

# Connecting a coding agent

For a [two-node lab](../start/two-nodes.md), set the app’s OpenAI-compatible base URL to `http://pollux:4000/v1` over Tailscale or `http://pollux.local:4000/v1` at home. Give each app a separate LiteLLM key so you can track usage and revoke its access independently.

Run `make key APP=pi` from `~/binarystar` on pollux, replacing `pi` with the app’s name. From a Mac you can run `ssh pollux 'cd ~/binarystar && make key APP=pi'`. Store the printed key in the app’s secret settings. For the checks below, make it available in your shell as `LITELLM_API_KEY`.

The hub’s **Connect** page has model IDs and examples. Open [**Models → Guide**](models.md#model-and-agent-guide) for settings specific to Pi, Claude Code, Codex CLI and other agents. Select the agent and model, then fill in the key. For Pi this gives you a provider for `~/.pi/agent/models.json` and the environment setting it reads. [Pi inside Open WebUI](terminal.md#pi) has its own key and configuration.

[![Connect with Everyday selected and a Python example that reads the API key from the environment](../assets/screenshots/connect.webp)](../assets/screenshots/connect.webp)

*Sample view of **Connect**. Select a model, then choose **Python** to copy a client example.* The hub example reads `LITELLM_KEY`. If you already set `LITELLM_API_KEY` for the checks below, use that name in the example too.

## Check the gateway

First ask the gateway which IDs the key can use. Then send a short chat request to a model whose weights you installed. The first call checks the gateway and key. The second checks the route to the serving box, model loading and generation.

```sh
base=http://pollux:4000/v1
curl -fsS -H "Authorization: Bearer $LITELLM_API_KEY" "$base/models"

curl -fsS "$base/chat/completions" \
  -H "Authorization: Bearer $LITELLM_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"gpt-oss-120b","messages":[{"role":"user","content":"What is 2 + 2?"}],"max_tokens":256}'
```

Look for the reply in `choices[0].message.content`. If the ID appears but generation fails, check [model files and logs](../operations/troubleshooting.md#a-model-is-missing-or-slow-to-start). For [Everyday](choosing.md), use `qwen4-35b-a3b` once both copies are installed.

In [Phase 1](../start/one-box.md), use `http://pollux:8080/v1` directly over Tailscale. The [direct server](../reference/endpoints.md) needs no key, serves only its own models and bypasses gateway usage logs.
