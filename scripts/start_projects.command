#!/bin/zsh
set -eu
cd "${0:A:h}/.."
if [[ -d backups/git/canvasdesk-builder.git || "$PWD" == */source-snapshots/* ]]; then
  echo '请从本地开发目录启动，避免在备份中创建运行数据。'
  exit 1
fi
interpreter=python3
if [[ -x .venv/bin/python3 ]]; then interpreter=.venv/bin/python3; fi
exec "$interpreter" -B server/run.py --projects "$@"
