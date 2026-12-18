#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -s release.json ] || [ ! -s server/runtime.py ]; then
  echo '请在解压后的运行包内执行构建脚本' >&2
  exit 1
fi
tag=${1:-canvasdesk-runtime:local}
case "$tag" in -*|*[!A-Za-z0-9./:_-]*) echo '镜像名无效' >&2;exit 1;;esac
set -- docker build --build-arg "WITH_POSTGRES=${WITH_POSTGRES:-0}" -t "$tag" .
if [ "${DRY_RUN:-0}" = 1 ]; then printf '%s\n' "$*";exit 0;fi
exec "$@"
