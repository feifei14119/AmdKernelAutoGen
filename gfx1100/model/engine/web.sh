#!/bin/bash
set -eu
echo http://127.0.0.1:18765
exec "$(dirname "$0")/run.sh" server.py
