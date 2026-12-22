"""Binary Star upgrades: every upgrade waiting for this box, how safe it looks, and the hub's buttons.

The hub's Upgrades section lists three kinds, each with the version it goes from and to, a verdict
(safe, check or breaking) with its reasons, and what it restarts:

  rebuild   a newer build of an image's tag upstream, or a container still on an older image than
            the box has (host/updates.py's hourly check). Button: Upgrade.
  pending   a version update Renovate found (the Dependency Dashboard issue on GitHub): waiting for
            approval, for its Monday schedule, or open as a pull request. Button, on a box with a
            GitHub token (make github-token): Approve (Get now), which ticks it on the dashboard and
            runs Renovate, so the pull request opens in minutes. Merge it on GitHub; the hub links
            there. Nothing on the box changes.
  deploy    a Renovate change merged on GitHub that this box doesn't have yet. Button: Deploy.

The verdict comes from three readings. The size of the jump: a major version, or a minor one before
1.0, may change behaviour. The release notes from (exclusive) to (inclusive), from the project's
GitHub releases or its CHANGELOG.md, or the commits between two builds: lines saying breaking,
removed, renamed, deprecated, migrate, no longer or incompatible are quoted. And the local helper
model (qwen3.5-4b, always loaded on pollux) reads the notes beside the lines of this repo that use
the dependency, and says in one sentence what, if anything, affects the lab. The worst of them
wins, but a quoted word counts only when its line names an option, variable or key the lab uses,
the helper agrees, or the helper couldn't read the notes (listed breaking changes stay "check"). A
new Python version looks up each package its Dockerfile pins with == in the index it installs from,
and is "breaking" when one has no build for it. A model engine (Halogen, Gufo, the llama.cpp toolbox, stable-diffusion.cpp) is always
"check": benchmark it, and re-measure each model's memory and capabilities (AGENTS.md).

A button writes a request to gateway/state/upgrade; a systemd path unit runs this as root, so the hub
never gets Docker or the repo. It acts on what it finds itself, never on what the request says:

  rebuild   pull each newer image, wait for a quiet moment (as host/autoupdate.py: no request on
            either box, no download, no backup, scan or cleanup; every 30 s for up to 30 minutes),
            restart what uses it with make recreate (the hub last).
  deploy    check that each file the change touches is on the box as some committed version (not
            edited here), then wait for a quiet moment, write the files as they are on GitHub's main
            now, set the same pin in .env when the change moved one in .env.example (only if .env
            had a committed value), and run the make targets the files need (make up for llm/, make
            gateway for gateway/, ...).
  then      everything that worked before must work again within 10 minutes: Docker, the hub,
            llama-swap, the firewall, every container with a restart policy (healthy, where it has a
            check). If not, it rolls back: the old image under its tag again, or the old files and
            .env lines, and the same make targets.

Each box keeps a read-only copy of the repo's history (/var/lib/bstar-upgrades/repo.git, from the
public GitHub repo; ~/binarystar stays a plain copy) to tell committed versions from local edits.
The list is made every 6 hours, after each run, and within 5 minutes of a Renovate change merged on
GitHub (a git request every 5 minutes sees main move), to gateway/state/upgrades.json; the run's
progress goes to gateway/state/upgrade-run.json. Both are what the hub shows.

From ~/binarystar:
  python3 host/upgrades                     # the list as last made, with verdicts and reasons
  sudo python3 host/upgrades scan           # make the list now
  sudo python3 host/upgrades run <id>       # what the button does, from here
  sudo python3 host/upgrades poll           # what the 5-minute timer does: the list again if a Renovate change was merged
  sudo python3 host/upgrades token          # keep a GitHub token for Approve, read from stdin (make github-token)
  sudo python3 host/upgrades install        # the path unit and the timers (make upgrades)
  sudo python3 host/upgrades uninstall

The modules, each using only those above it:
  base      where things are, the constants, commands, git, GitHub, JSON files
  rebuilds  newer builds of the images in use
  renovate  Renovate's version updates, from its dashboard
  merged    Renovate changes merged on GitHub that this box lacks
  restarts  the make targets an upgrade needs
  verdict   how safe each looks: the jump, the notes, the helper model, Python wheels
  listing   scan (the list the hub shows) and show
  runs      the buttons: Upgrade, Deploy, Approve, each checked and rolled back; poll
  units     the systemd units, and the GitHub token
  cli       the commands
Tests: host/test_upgrades.py (make test).
"""
