"""Model fetcher: a web page on :8090 to download any GGUF model from Hugging Face to either box.

The library lists every model on the NAS and on both boxes, each with its model card (the
Hugging Face facts and README, cached for a week), and copies a version from the NAS to a box or
from a box to the NAS. Paste a Hugging Face link (or org/repo) to get a new one. The page checks it first: which GGUF versions it has,
their sizes, whether there is room on the drive, whether it fits one box's GPU memory or needs
cluster mode, and whether this box or the NAS already has it. Then it downloads the chosen
version one file at a time (resumes after drops, checks each file's SHA-256), optionally copies
it to the NAS, and can add it to the box's llama-swap config.

Runs on both boxes ("fetcher" in models/compose.yaml, as python3 -m fetcher). Either box's page shows both: requests
for the other box go to its fetcher over the private link. People open it through the hub, at
http://<box>/models/, which asks for the hub's password and passes each request on (hub/server.py).
So :8090 itself answers only this box (the hub) and the other box's fetcher over the link; a browser
that opens it directly is sent to /models/ on the hub.

The modules, each using only those above it:
  base      this box and the other, where models live, the NAS, small helpers
  files     which files of a folder make a version, and how many bytes of it are here
  hf        Hugging Face: links, a repo's versions, the check before a download
  serving   this box's llama-swap config: what it serves, and adding a model to it
  jobs      the downloads and copies: kept one file per model in /models/.downloads, as the page sees them
  worker    the one download or copy running: Hugging Face, the NAS, joining parts
  library   the models on this box and the NAS, and their model cards
  server    the page (page/) and its API; requests for the other box go on to its fetcher
Tests: models/test_fetcher.py (make test). Standard library only.
"""
