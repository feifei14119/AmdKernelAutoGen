#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
unit=amd-kernel-gfx1100-web.service
url=http://127.0.0.1:18765/
if ! systemctl --user is-active --quiet "$unit"; then
    if ss -Hltn 'sport = :18765' | grep -q .; then
        echo "端口 18765 已被占用，未启动新服务。" >&2
        exit 1
    fi
    systemd-run --user --collect --unit="$unit" --working-directory="$PWD" \
        --setenv="ROCR_VISIBLE_DEVICES=${ROCR_VISIBLE_DEVICES:-0}" \
        --setenv="PYTHON=${PYTHON:-$HOME/repo/ff-model-play/venv/llm/bin/python}" \
        "$PWD/web.sh"
fi
for ((i=0;i<100;i++)); do
    systemctl --user is-active --quiet "$unit" || break
    if curl --noproxy '*' -fs --max-time 1 "$url" >/dev/null; then
        echo "网页服务已就绪 $url"
        exit 0
    fi
    sleep 0.2
done
echo "网页服务未就绪，请检查日志 journalctl --user -u $unit -n 30" >&2
exit 1
