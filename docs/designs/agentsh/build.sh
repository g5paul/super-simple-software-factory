#!/bin/bash
# Build the fork's agentsh three times the release's way: CGO on, linked to libseccomp.
# The script that built f04de696 on the PC (x86-64, 2026-12-11) and in the Mac's VM (arm64, 2026-12-15),
# with the build folder as an argument. The folder holds src/, an export of the commit:
#   git -C ~/github/agentsh archive <commit> | tar -x -C <folder>/src
# Usage: bash build.sh <folder> <commit>    The three sha256s should match.
set -e
D="$(cd "${1:?give the build folder}" && pwd)"
C="${2:?give the short commit, as f04de696}"
[ -d "$D/src" ] || { echo "no $D/src"; exit 1; }
for n in 1 2 3; do
  mkdir -p "$D/out$n"
  podman run --rm -v "$D/src":/src:Z -v "$D/out$n":/out:Z -w /src -v agentsh-gocache:/root/.cache/go-build -v agentsh-gomod:/go/pkg/mod -e CGO_ENABLED=1 docker.io/library/golang:1.25.4-bookworm bash -c "apt-get update -qq >/dev/null && apt-get install -y -qq libseccomp-dev >/dev/null 2>&1 && go build -trimpath -ldflags '-s -w -X main.version=0.20.6-dev.fork+$C -X main.commit=$C' -o /out/agentsh ./cmd/agentsh"
done
sha256sum "$D"/out*/agentsh
