# shellcheck shell=bash
# Sourced by the shell scripts that read .env. Takes each KEY=value line as data, as docker compose
# does, and never runs it: sourcing .env runs the second word of an unquoted value with a space in
# it (NORDVPN_COUNTRY=United States) as a command. Matching quotes around a value are removed.
dotenv() {
  local k v
  [[ -f "$1" ]] || return 0
  while IFS='=' read -r k v || [[ -n "$k" ]]; do
    [[ "$k" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    v="${v%$'\r'}"
    if [[ "$v" =~ ^\"(.*)\"$ || "$v" =~ ^\'(.*)\'$ ]]; then v="${BASH_REMATCH[1]}"; fi
    export "$k=$v"
  done < "$1"
}
