#!/bin/bash
# Host-side wrapper: the only host requirement is docker.
#   docker/extract.sh <command> <project-dir> <pack-dir> [extra eptakode-extract args]
# command: detect | init | run | verify.  PERL_VERSION selects the image (default 5.40).
set -euo pipefail
PERL_VERSION="${PERL_VERSION:-5.40}"
IMAGE="${EPTAKODE_IMAGE:-eptakode-extract-perl:perl${PERL_VERSION}}"
cmd="$1"; src="$(cd "$2" && pwd)"; mkdir -p "$3"; out="$(cd "$3" && pwd)"; shift 3
if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "error: image $IMAGE does not exist on this machine (it is built locally, not pulled)." >&2
    echo "build it first:  make extract-image PERL_VERSION=${PERL_VERSION}" >&2
    printf '{"status": "usage_error", "exit_code": 4, "problems": ["image %s not built"], "next": ["make extract-image PERL_VERSION=%s"]}\n' "$IMAGE" "$PERL_VERSION"
    exit 4
fi
exec docker run --rm --user "$(id -u):$(id -g)" \
    -v "$src":/src:ro -v "$out":/out \
    ${EPTAKODE_DOCKER_ARGS:-} "$IMAGE" "$cmd" "$@"
