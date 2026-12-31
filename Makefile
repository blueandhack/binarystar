# Run on a box from the repo root. Reads NODE, LLM_CONFIG etc. from .env.
include .env
export

# Docker's builder adds a provenance record with a timestamp to every image it builds, so even an
# unchanged rebuild got a new image ID (and looked like an update waiting for a restart). These
# images never leave the box: without the record, an unchanged rebuild is the same image.
BUILDX_NO_DEFAULT_ATTESTATIONS := 1

LLM     = docker compose -f llm/compose.yaml --env-file .env
# With NORDVPN_PRIVATE_KEY in .env, the chat page's tools go out through NordVPN (gateway/compose.vpn.yaml),
# unless the hub's VPN switch wrote off to gateway/state/vpn (host/vpn.py).
VPN_ON  = $(if $(NORDVPN_PRIVATE_KEY),$(if $(filter off,$(shell cat gateway/state/vpn 2>/dev/null)),,on))
# With PRIVATE_EXIT_PRIVATE_KEY too (make private-exit), a fifth tunnel to your own WireGuard server
# carries the sites on its list (gateway/compose.private.yaml).
PRIVATE_ON = $(if $(VPN_ON),$(if $(PRIVATE_EXIT_PRIVATE_KEY),on))
GATEWAY = docker compose -f gateway/compose.yaml $(if $(VPN_ON),-f gateway/compose.vpn.yaml) \
	$(if $(PRIVATE_ON),-f gateway/compose.private.yaml) --env-file .env
OPS     = docker compose -f ops/compose.yaml --env-file .env
MODELS  = docker compose -f models/compose.yaml --env-file .env
HUB_PEER = $(if $(filter castor,$(NODE)),pollux=http://$(POLLUX_LINK_IP):80,castor=http://$(CASTOR_LINK_IP):80)
export HUB_PEER
HUB     = docker compose -f hub/compose.yaml --env-file .env
# LiteLLM, the videos page, the approvals judge, the assistant and the file reader restart when their file changes: compose sees a new label.
GATEWAY_SHAS = LITELLM_CONFIG_SHA=$$(sha256sum gateway/litellm.yaml | cut -c1-16) \
	VIDEOS_SHA=$$(sha256sum gateway/videos.py | cut -c1-16) \
	APPROVALS_SHA=$$(sha256sum gateway/approvals.py | cut -c1-16) \
	ASSISTANT_SHA=$$(sha256sum gateway/assistant/*.py | sha256sum | cut -c1-16) \
	FILEREADER_SHA=$$(sha256sum gateway/filereader.py | cut -c1-16)

.PHONY: egress help up down restart logs status webui gateway webui-models assistant-check test gmail-client gmail-logout plaid-client plaid-logout monitor key bench check fetcher hub uplink firewall password backup updates autoupdate upgrades github-token node recreate cleanup memory vpn-switch vpn-apply private-exit cluster-switch cables strixfold pi-terminal desktop-terminal terminal-tools strix

help:          ## list targets
	@echo; sed 's/^/  /' assets/logo/terminal/eclipse.ans; echo
	@grep -hE '^[a-z-]+:.*##' Makefile | sed 's/:.*## /\t/'

up:            ## build and start this box's model server, hub (:80), model fetcher (:8090) and node metrics
	$(LLM) --profile build-only build halogen-engine
	@if grep -q "comfyui-run" llm/config/$(LLM_CONFIG); then $(LLM) --profile build-only build comfyui-engine; fi
	$(LLM) up -d --build
	$(HUB) up -d
	$(MODELS) up -d
	$(OPS) --profile node up -d

down:          ## stop everything this repo started on this box
	-$(GATEWAY) down
	-$(OPS) --profile monitor down
	-$(MODELS) down
	-$(HUB) down
	$(LLM) down

restart:       ## restart the model server (picks up a changed LLM_CONFIG)
	$(LLM) up -d --force-recreate

logs:          ## follow the model server's log
	$(LLM) logs -f

status:        ## which models are loaded right now
	@curl -fsS localhost:8080/running && echo

webui:         ## Phase 1: Open WebUI talking straight to this box's llama-swap
	OPENWEBUI_API_BASE=http://host.docker.internal:8080/v1 OPENWEBUI_LITELLM_KEY=none \
	  $(GATEWAY) up -d --no-deps open-webui

gateway:       ## Phase 2, on pollux: LiteLLM + Open WebUI in front of both boxes (restarts LiteLLM if litellm.yaml changed)
	$(if $(NORDVPN_PRIVATE_KEY),docker compose -f gateway/compose.yaml -f gateway/compose.vpn.yaml --env-file .env build tunnel-1 vpn-search)
	@mkdir -p $(MODELS_DIR)/binarystar/poses   # the Pose picker's pictures (models/pull.sh poses), for Open WebUI
	$(GATEWAY_SHAS) $(GATEWAY) up -d --build --remove-orphans
	-python3 gateway/webui-models.py
	-@LITELLM_MASTER_KEY=$(LITELLM_MASTER_KEY) ./gateway/pi-terminal.sh
	-@./gateway/desktop-terminal.sh
	-@$(MAKE) --no-print-directory terminal-tools

gmail-client:  ## on pollux, once: your Google OAuth client for each account's Connect (chat page Settings; kept encrypted with the TPM)
	sudo ./host/gmail.py client

gmail-logout:  ## on pollux: revoke every account's Gmail and Calendar access at Google and delete it
	sudo ./host/gmail.py logout

plaid-client:  ## on pollux, once: your Plaid keys for each account's banks (sandbox or production; kept encrypted with the TPM)
	sudo ./host/plaid.py client

plaid-logout:  ## on pollux: remove every account's banks at Plaid and here
	sudo ./host/plaid.py logout

pi-terminal:   ## on pollux: Pi's models in the models' terminal (gateway/pi-models.json) and a LiteLLM key for them only
	@LITELLM_MASTER_KEY=$(LITELLM_MASTER_KEY) ./gateway/pi-terminal.sh

desktop-terminal: ## on pollux: a smoother Desktop tab in the models' terminal (no compositor, outline moves, flat backdrop)
	@./gateway/desktop-terminal.sh

terminal-tools: ## on pollux: tell the models' terminal what it has installed (gateway/terminal-tools.md, as a skill)
	@docker exec -i open-terminal sh -c 'mkdir -p ~/.agents/skills/workspace-tools && cat > ~/.agents/skills/workspace-tools/SKILL.md' < gateway/terminal-tools.md
	@echo "terminal-tools: the workspace-tools skill written"

cluster-switch: ## on each box: the hub's Cluster row, DeepSeek mode on both boxes (host/cluster.py; once, again after UNITS change)
	sudo ./host/cluster.py install

vpn-switch:    ## on pollux: the hub's VPN switch, and the tunnels' moves to new servers (once; again after UNITS change)
	sudo ./host/vpn.py install

private-exit:  ## on pollux: your own WireGuard server as the private exit: make private-exit < pollux.conf (ARGS=--remove)
	@python3 host/vpn.py private-exit $(ARGS)
	@$(MAKE) --no-print-directory gateway hub

vpn-apply:     # what the switch runs (host/vpn.py): the tools and Open WebUI's resolver, with or without the VPN
	$(GATEWAY) up -d --no-build --remove-orphans resolver searxng playwright jupyter open-terminal

webui-models:  ## on pollux: plain names, descriptions and box icons for the models on the chat page
	python3 gateway/webui-models.py

assistant-check: ## on pollux: does the Assistant still work with this Open WebUI and Open Terminal (upgrades run it too)
	python3 gateway/assistant-check.py --chat

test:          ## offline tests: the assistant, videos, the hub, the Models page, upgrades, the VPN, cluster mode. On a Mac, run these lines from ~/binarystar
# -b: what a test prints (logs of failures it causes on purpose) is shown only when that test fails
	@if [ ! -f gateway/test_assistant.py ]; then echo "no Assistant on $(NODE): its tests are pollux's"; \
	else cd gateway && python3 -m unittest -b test_assistant && \
	if docker image inspect binarystar/videos >/dev/null 2>&1; then \
	  echo "test_videos in the videos image (its Python and ffmpeg), without a network:"; \
	  docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 -v "$$PWD:/t/gateway:ro" -w /t/gateway binarystar/videos python3 -m unittest -b test_videos; \
	else python3 -m unittest -b test_videos; fi; fi
	python3 -m unittest -b hub.test_hub
	cd models && python3 -m unittest -b test_fetcher
	cd host && python3 -m unittest -b test_upgrades test_vpn test_cluster test_cleanup test_plaid test_egress

monitor:       ## Phase 4, on pollux: Prometheus (:9090) and Grafana (:3001)
	$(OPS) --profile monitor up -d --build

backup:        ## on pollux: back up the chat page and LiteLLM to the NAS now (nightly: sudo ./ops/backup.sh install)
	./ops/backup.sh run

memory:        ## what each model and container costs in memory: a 15 s timer for the hub (once per box), then the numbers now
	sudo ./host/memory.py install
	@sudo ./host/memory.py

updates:       ## check this box for updates and vulnerabilities: hourly and weekly timers (once per box), then what they found
	sudo ./host/updates.py install
	@sudo ./host/updates.py status

autoupdate:    ## install Docker and Tailscale updates at night while the boxes are quiet: a nightly timer (once per box), then what it would install
	sudo ./host/autoupdate.py install
	@./host/autoupdate.py

upgrades:      ## the hub's Upgrades list and its buttons: a path unit and its timers (once per box), then the list
	sudo python3 host/upgrades install
	@sudo python3 host/upgrades scan >/dev/null; python3 host/upgrades
github-token:  ## keep a GitHub token for the hub's Approve button: asked for, kept encrypted (ARGS=--remove deletes it)
	sudo python3 host/upgrades token $(ARGS)

node:          ## (re)start this box's metrics exporters (node-exporter and its helpers)
	$(OPS) --profile node up -d

recreate:      # what the hub's Upgrade button runs (host/upgrades): SERVICES of PROJECT on the images now on the box; builds and pulls nothing
	@test -n "$(SERVICES)" || (echo "usage: make recreate PROJECT=hub|models|ops|gateway SERVICES='a b'" && exit 1)
	$(if $(filter gateway,$(PROJECT)),$(GATEWAY_SHAS) $(GATEWAY),$(if $(filter hub,$(PROJECT)),$(HUB),$(if $(filter models,$(PROJECT)),$(MODELS),$(if $(filter ops,$(PROJECT)),$(OPS),$(error PROJECT must be hub, models, ops or gateway))))) up -d --no-deps --no-build $(SERVICES)

cleanup:       ## remove images nothing uses or names any more: a weekly timer (once per box), then what it would remove now
	sudo ./host/cleanup.py install
	@./host/cleanup.py

key:           ## make a per-app gateway key: make key APP=zed
	@test -n "$(APP)" || (echo "usage: make key APP=<name>" && exit 1)
	@curl -fsS localhost:4000/key/generate \
	  -H "Authorization: Bearer $(LITELLM_MASTER_KEY)" -H 'Content-Type: application/json' \
	  -d '{"key_alias":"$(APP)","metadata":{"app":"$(APP)"}}' \
	  | python3 -c 'import json,sys;print(json.load(sys.stdin)["key"])'

bench:         ## speed test one model on this box: make bench MODEL=gpt-oss-120b
	@test -n "$(MODEL)" || (echo "usage: make bench MODEL=<id>" && exit 1)
	python3 bench/bench.py --base http://localhost:8080/v1 --model $(MODEL) --textfile

hub:           ## (re)start the hub page on port 80
	$(HUB) up -d --force-recreate

password:      ## set the password for this box's hub and Models page (asks for it), then restart the hub
	@python3 -m hub password
	$(HUB) up -d --force-recreate

fetcher:       ## (re)start the model fetcher (the Models page, served by the hub at /models/)
	$(MODELS) up -d --force-recreate

uplink:        ## find the link and router ports, share a router cable (run once on each box; automatic after)
	sudo ./host/uplink.sh install

egress:        ## count what each app sends outside, and block the ones that need nothing there (once per box), then the numbers
	sudo ./host/egress.py install
	@sleep 3; ./host/egress.py

firewall:      ## let the pages and models answer only Tailscale and the link, not the home network (once per box)
	sudo ./host/firewall.sh install

strix:         ## Phase 3: build hyukudan's engine for DeepSeek cluster mode (cluster/strix; about 20 minutes, once per box)
	@test -n "$(STRIX_IMAGE)" -a -n "$(STRIX_COMMIT)" || { echo "copy STRIX_COMMIT and STRIX_IMAGE from .env.example into .env" >&2; exit 1; }
	docker build -t $(STRIX_IMAGE) --build-arg STRIX_COMMIT=$(STRIX_COMMIT) cluster/strix

strixfold:     ## Phase 3, on castor: build StrixFold for DeepSeek cluster mode (cluster/strixfold; about 20 minutes)
	./cluster/strixfold/build.sh

cables:        ## on each box: addresses for the two USB4 cables, which StrixFold uses (cluster/cables.sh; once)
	sudo ./cluster/cables.sh install

check:         ## Phase 0 checks: kernel limits, GPU nodes, link, Tailscale
	@./host/check.sh
