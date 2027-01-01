"""Render a self-contained, searchable S7 comparison table."""
import csv
from html import escape
from pathlib import Path

root = Path(__file__).resolve().parent
with (root / "performance.csv").open() as f:
    rows = list(csv.DictReader(f))
fields = "status model phase op m n k dtype layout lda ldb ldc output ours_us rocwmma_us llama.cpp_us hipblas_us ours_TFLOPS ours_over_fastest rounds evidence".split()
count = sum(bool(r["ours_us"]) for r in rows)
with (root / "index.html").open("w") as page:
    page.write(f"""<!doctype html><html lang=zh><meta charset=utf-8>
<title>gfx1100 GEMM</title><style>
body{{font:14px system-ui;color:#15343a;margin:2rem}}
table{{border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums}}
th,td{{padding:7px;text-align:right;border-bottom:1px solid #dde4e6}}
th{{background:#15343a;color:white;position:sticky;top:0}}
tr:hover{{background:#eef7fa}}.needs_analysis{{color:#ad4200}}.measured{{color:#087456}}
input{{padding:8px;width:24rem}}</style>
<h1>gfx1100 GEMM · 已测 {count} / {len(rows)}</h1>
<p>单算子整 kernel 中位耗时（μs），batch 1，预填充 128 或单 token 解码，KV 长度 128。
各布局及可选融合见 <a href="README.md">问题说明</a>。<a href="performance.csv">下载 CSV</a></p>
<p>耗时比 = 我们 / 同组最快外部实现。超过 1.10 标为待分析。空白表示未测或不适用。
llama.cpp 包括实际 GGML 路径所需的转换。AUTO 频率下各轮可能波动。</p>
<input type=search placeholder="按模型、形状、类型或状态筛选" oninput="for(let r of document.querySelectorAll('tbody tr'))r.hidden=!this.value.toLowerCase().split(' ').every(w=>r.textContent.toLowerCase().includes(w))">
<table><thead><tr>""")
    page.write("".join(f"<th>{k}</th>" for k in fields)+"</tr></thead><tbody>")
    for r in rows:
        page.write(f'<tr class="{escape(r["status"])}">')
        for k in fields:
            v = escape(r[k])
            if k == "evidence" and v:
                v = f'<a href="{v}">JSON</a>'
            page.write(f"<td>{v}</td>")
        page.write("</tr>\n")
    page.write("</tbody></table></html>")
