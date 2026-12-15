---
name: workspace-tools
description: What this Linux workspace has installed and how to use it — languages through mise (Go, Rust, Java, more Node or Python versions), databases through `db` (Postgres, MariaDB, Redis), debuggers (gdb, lldb, valgrind, strace) and search tools. Read it before installing a language, a database or a tool.
---

# This workspace's tools

Only the home folder (`~`) is kept. Everything outside it comes from the image and is reset when
the image is rebuilt, so `sudo apt install` lasts only until then. Install what should stay into
`~`: languages with mise, Python packages with `uv` into a project's `.venv`, Node packages into a
project's `node_modules`.

## Already installed

- Build: gcc, g++, clang, make, cmake, git, gh
- Languages: Python 3.12 (`uv`, `pip`), Node 22 (`npm`), Ruby
- Debugging: gdb, lldb, valgrind, strace, ltrace, lsof, htop
- Search and checks: `rg` (ripgrep), `fd`, `jq`, `yq`, `shellcheck`, `http` (HTTPie), sqlite3
- Database clients: `psql`, `mariadb`, `redis-cli`

## More languages: mise

`mise use -g go@latest` (or `rust`, `java@21`, `node@24`, `python@3.13`, `bun`, `deno`, ...)
installs a language into `~/.local/share/mise`, where it stays; its commands are on the PATH at
once. Inside a project, `mise use go@1.25` pins the version for that folder only. `mise ls` lists
what is installed.

## Databases: `db`

`db start` starts Postgres, MariaDB and Redis (or name one: `db start postgres`); `db stop` and
`db status` likewise. Their data stays in `~/db`. They listen on 127.0.0.1 only, without passwords:

- Postgres: 127.0.0.1:5432, user and database `user`; `psql` connects with no options.
- MariaDB: 127.0.0.1:3306, user `user`, no password; `mariadb` connects with no options.
- Redis: 127.0.0.1:6379; `redis-cli`.

They do not start by themselves: run `db start` before using one. For DuckDB, `uv pip install duckdb`
in the project's environment.

## Limits

16 GB of memory, 8 CPUs and 2048 processes. There is no Docker daemon, and `perf` doesn't work
here. gdb, valgrind and strace work on programs you start yourself.
