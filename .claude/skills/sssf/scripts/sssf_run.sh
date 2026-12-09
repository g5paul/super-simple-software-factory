#!/bin/sh
# SSSF's launcher: every adws script's first line runs `sh sssf_run.sh <script> <args>`.
# Why it is a file: the inline form with the floor and a message is over the 255 bytes
# Linux reads of a first line.
# It starts no program except uv: PATH is cleaned with builtins only (set, for, case,
# printf), so a tr, grep, paste or dirname planted in a relative PATH entry never runs.
floor=3.11
refuse() { echo "SSSF: $1 Install one: uv python install 3.12" >&2; exit 1; }
# Keep only absolute PATH entries; set -f and IFS stay inside the subshell.
clean=$(set -f; IFS=:; c=; for e in $PATH; do case "$e" in /*) c="${c:+$c:}$e";; esac; done; printf %s "$c")
[ -n "$clean" ] || refuse "PATH has no absolute folder."
# No config, no project, no .venv: only a Python outside the repo that meets the floor.
py=$(PATH="$clean" uv python find --no-config --no-project --system ">=$floor") || refuse "uv found no Python $floor or later outside the repo."
case "$py" in /*) ;; *) refuse "uv printed no Python path.";; esac
case "$py" in *"
"*) refuse "uv printed more than one line.";; esac
# --no-project: a script with no `# /// script` block would otherwise make uv sync and build
# the project in the folder (.venv, uv.lock, its build backend).
# An adw_*.py keeps its own folder off the front of sys.path; its header removes the variable,
# so nothing the script starts inherits it.
case "${1##*/}" in adw_*.py) export PYTHONSAFEPATH=1;; esac
exec uv run --no-config --no-project --python "$py" "$@"
