#!/usr/bin/env bash
set -euo pipefail
unit=amd-kernel-gfx1100-web.service
state=$(systemctl --user show "$unit" -p LoadState --value)
if [[ "$state" == not-found ]]; then
    echo "脚本管理的网页服务未运行。"
else
    systemctl --user stop "$unit"
    echo "网页服务已关闭。"
fi
