#!/usr/bin/env bash
# Move the hub, the agentsh fork and sssf-private between the PC and the Mac.
# Usage: ./sssf-bundle.sh make | receive | list | --help
# The how-to is docs/moving-machines.md.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
exec python3 -I tools/hub_bundle.py "$@"
