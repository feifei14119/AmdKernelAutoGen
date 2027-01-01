"""Stable result entry points. Publishers hold the GEMM writer lock."""

import json
import shutil
import tempfile
from datetime import datetime
from html import escape
from pathlib import Path

from asm_opt.core import require
from asm_opt.frontend import parse

from workflow import clean

HOME = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GEMM · gfx1100 交付中心</title>
<style>
*{box-sizing:border-box}body{background:#f2f5f8;color:#132d45;font:16px/1.65 system-ui;margin:0}
main{max-width:1050px;margin:7vh auto;padding:24px}header{border-bottom:1px solid #cad6df;margin-bottom:30px}
small{font:600 13px monospace;letter-spacing:.1em;color:#43627a}h1{font-size:clamp(32px,5vw,50px);margin:8px 0 22px}
article{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:22px}
section{--color:#086e68;background:white;border-radius:14px;border-top:5px solid var(--color);padding:25px;box-shadow:0 4px 16px #17395b09}
#hardware{--color:#2759a2}h2{margin:0;font-size:25px}p,footer{color:#476378}b{display:block;margin:18px 0;overflow-wrap:anywhere}
a{color:var(--color);margin-right:16px;display:inline-block;padding:5px 0;text-underline-offset:4px}
a:first-child{display:block;width:fit-content;background:var(--color);color:white;text-decoration:none;padding:8px 16px;border-radius:7px;margin-bottom:12px}
footer{margin-top:24px;font-size:14px}nav[hidden]{display:none}
</style>
<main><header><small>GFX1100 &nbsp; / &nbsp; WAVE32</small><h1>GEMM 交付中心</h1></header>
<article>
<section id="offline"><h2>离线模拟</h2><p>gpu_sim · 稳态 coreloop · 全卡 FLOP/sclk 越高越好</p>
<b>暂无离线结果</b><nav hidden><a href="offline/index.html">查看最新离线报告 →</a>
<a href="offline/summary.md">汇总 Markdown</a><a href="offline/summary.json">JSON</a>
<a href="offline/history/index.html">历史批次</a>
<p id="versions">尚未核对离线工具版本</p>
<small>代码更新后运行 python3 -B workflow.py offline status 刷新</small></nav></section>
<section id="hardware"><h2>Online · 最终内核</h2><p>主循环性能、读取带宽、各阶段源码与 ttrace</p>
<b>暂无真机结果</b><nav hidden><a href="hardware/index.html">查看最新真机报告 →</a>
<a href="hardware/summary.md">汇总 Markdown</a><a href="hardware/summary.json">JSON</a>
<a href="hardware/history/index.html">历史批次</a></nav></section>
</article><footer>离线包中 HIP 和两种 ASM 基准已通过真机正确性校验。ISA 优化候选未上机，性能仅为模拟。真机推荐独立复验，历史批次按各自计时范围解读。</footer>
<noscript><a href="offline/index.html">离线报告</a> <a href="hardware/index.html">真机报告</a></noscript></main>
<script>
function showReport(id, text, files) {
 const card=document.getElementById(id), nav=card.querySelector("nav");
 card.querySelector("b").textContent=text; nav.hidden=false;
 nav.append(document.createElement("hr"));
 for(const [title,path] of files){
   const a=document.createElement("a");a.href=id+"/"+path;a.textContent=title;nav.append(a);
 }
}
</script>
<script src="offline/overview.js"></script><script src="offline-versions.js"></script><script src="hardware/overview.js"></script></html>
"""


def write_versions(base, status):
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    label = f"上次核对 {stamp} · " + " · ".join(f"{k} {v}" for k,v in status.items())
    if any(v != "一致" for v in status.values()):
        label += "。请重新运行 offline fresh --gpu 并重放。"
    with tempfile.NamedTemporaryFile(mode="w", dir=base, delete=False) as stream:
        stream.write('document.getElementById("versions").textContent=' + json.dumps(label) + ";\n")
    Path(stream.name).replace(base / "offline-versions.js")


def portal_html(base):
    if not (base / "isa_opt/index.html").is_file():
        return HOME
    return HOME.replace(
        "</article>",
        '</article><footer><a href="isa_opt/index.html">ISA 优化实验与历史复验 →</a></footer>',
    )


def flat_isa(source):
    """Expand macros in place, retaining labels, metadata and the runtime loop."""
    program = parse(source)
    return program.render(list(range(len(program.code))), flat=True)


def overview(folder, kind, text, links):
    data = json.dumps([kind, text, links], ensure_ascii=False)
    (folder / "overview.js").write_text(f"showReport(...{data});\n")


def history_index(history):
    history.mkdir(exist_ok=True)
    entries = [p for p in history.iterdir() if p.is_dir() and (p / "manifest.json").is_file()]
    links = "".join(
        f'<li><a href="{escape(p.name)}/index.html">{escape(p.name)}</a></li>'
        for p in sorted(entries, key=lambda p: p.name.rsplit("-", 1)[-1], reverse=True)
    )
    html = (
        '<!doctype html><html lang="zh"><meta charset="utf-8"><title>GEMM 历史批次</title>'
        '<main style="font:17px/2 system-ui;max-width:900px;margin:5vh auto">'
        '<a href="../../index.html">返回交付中心</a><h1>历史批次</h1>'
        f"<ul>{links}</ul>" + ("" if links else "<p>尚无更早的交付。</p>") + "</main></html>\n"
    )
    (history / "index.html").write_text(html)


def install(stage, dest, *, archive=None):
    """Swap verified directories. Preserve the old tree until publication succeeds."""
    clean.check(dest)
    if dest.exists() and not (dest / "manifest.json").exists():
        require(all(p.name == "history" for p in dest.iterdir()), "unmanaged result directory")
    if archive:
        require(not (dest / "history" / archive).exists(), "duplicate history id")
    base = dest.parent
    base.mkdir(parents=True, exist_ok=True)
    require(not (base / "manifest.json").exists(), "legacy result layout requires migration")
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        tmp = Path(tmp)
        old = tmp / "previous"
        history = stage / "history"
        home = tmp / "index.html"
        home.write_text(portal_html(base))
        if dest.exists():
            dest.rename(old)
        try:
            if (old / "history").exists():
                (old / "history").rename(history)
            if archive and (old / "manifest.json").exists():
                history.mkdir(exist_ok=True)
                shutil.copytree(old, history / archive)
            history_index(history)
            stage.rename(dest)
            home.replace(base / "index.html")
        except BaseException:
            if not stage.exists():
                dest.rename(stage)
            if old.exists():
                if archive and (history / archive).exists():
                    shutil.rmtree(history / archive)
                if history.exists():
                    history.rename(old / "history")
                old.rename(dest)
            raise
