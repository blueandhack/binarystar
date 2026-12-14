# Connecting a coding agent

Every request to the gateway needs a key, so give the agent one of its own rather than the master key. Its usage is then logged apart, and deleting the key cuts off that agent only. From a Mac, `ssh pollux 'cd ~/binarystar && make key APP=pi'` prints it.

Open the **Guide** on the [Models page](models.md), pick the model and the agent, and paste the key into the key box: the settings it shows (for pi, a provider for `~/.pi/agent/models.json` and an `export LITELLM_API_KEY=...` line) come filled in. llama-swap at `http://<box>:8080/v1` takes no key, but only over Tailscale, without usage logs, and only for the models that box serves.

## Check the gateway

With an app key in `LITELLM_API_KEY`, list the model IDs the app may use from a Tailscale client.

```sh
curl -fsS -H "Authorization: Bearer $LITELLM_API_KEY" http://pollux:4000/v1/models
```

See [endpoints](../reference/endpoints.md) and [choosing a model](choosing.md).
