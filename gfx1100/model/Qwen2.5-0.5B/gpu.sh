#!/bin/bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
exec "$here/../engine/run.sh" cli.py "${here##*/}" "$@"
