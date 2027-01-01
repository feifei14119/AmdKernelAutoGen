#!/bin/bash
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
pci=${GPU_PCI:-0000:03:00.0}
cmd=(/usr/bin/python3 -I -S "$here/lock_server.py" --pci "$pci")
case "${1:-lock}" in
  status) exec "${cmd[@]}" --probe ;;
  restore) exec sudo -- "${cmd[@]}" --restore ;;
  lock)
    if (( $# > 1 && $# != 4 )); then
      echo "用法: $0 lock [GCLK MCLK FCLK]（MHz）" >&2
      exit 2
    fi
    echo "请保持终端开启。等待 Online 连接后设置三域并带载验收。退出时自动恢复 AUTO。"
    exec sudo -- "${cmd[@]}" --sclk "${2:-500}" --mclk "${3:-1249}" --fclk "${4:-2301}" --seconds "${GPU_LOCK_SECONDS:-14400}"
    ;;
  *) echo "用法: $0 [lock [GCLK MCLK FCLK] | status | restore]" >&2; exit 2 ;;
esac
