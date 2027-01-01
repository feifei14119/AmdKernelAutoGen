"""Require a source-backed strategy review without changing the search objective."""
import json
from hashlib import sha256
from pathlib import Path

from gemm_pipeline import LDS_LAYOUTS, LDS_WIDTHS, frozen_digest

ROOT = Path(__file__).resolve().parents[1] / "knowledge"


def prepare(root=ROOT):
    """Read the complete catalog before enumeration, including offline designs."""
    manifest = json.loads((root / "strategies.json").read_text())
    check_controls(manifest)
    if "layouts" not in manifest["controls"].get("output", {}):
        raise ValueError("Knowledge 缺少 LDS 宽写契约")
    catalog = manifest["strategies"]
    docs = {path.name: path.read_text() for path in root.glob("*.md")}
    if not catalog or set(docs) != {"README.md", *(entry[0] for entry in catalog.values())}:
        raise ValueError("Knowledge 清单与文档集合不一致")
    for key, (name, heading) in catalog.items():
        if not any(line in ("## " + heading, "### " + heading) for line in docs[name].splitlines()):
            raise ValueError(f"Knowledge 缺少策略章节 {key} / {name}")
    manifest["sources"] = {name: sha256(text.encode()).hexdigest() for name, text in sorted(docs.items())}
    return manifest


def check_controls(manifest):
    """The catalog can express only complete matched controls supported by the ABI."""
    keys = manifest.get("strategies", {})
    controls = manifest.get("controls", {})
    # Older snapshots predate the optional wave-local exchange.
    base = dict(direct_width_B=4, lds_widths_B=list(LDS_WIDTHS))
    tiled = dict(base, layouts=list(LDS_LAYOUTS))
    if "output" in controls and controls["output"] not in (base, tiled, dict(tiled, store_ring_slots=[1, 2])):
        raise ValueError("Knowledge LDS 写回对照集合不完整")
    expected = {"A": "pre_shuffle_A", "B": "pre_shuffle_B", "AB": "pre_shuffle_AB"}
    if (controls.get("pre_shuffle") != expected or not set(expected.values()) <= keys.keys()
            or controls.get("wave_pair_lds") != {"A": "M", "B": "N"}
            or controls.get("inst_prefetch_distance") != [1, 2, 3]
            or not {"wave_pair_lds", "instruction_prefetch"} <= keys.keys()):
        raise ValueError("Knowledge 对照集合与物理布局或取指距离不符")


def pair_axes(ir, mapping):
    """Axis must be staged, with complete pairs of independent output fragments."""
    repeats = dict(zip("MN", ir["wave_repeat_mn"]))
    return [s for s in "AB" if s in ir["staged"] and repeats[mapping[s]] % 2 == 0]



def review(row, plan):
    """Distinguish the IR we actually handed off from opportunities and gaps."""
    ir, p = row["frozen_ir"], row["problem"]
    request, hw = plan["constraints"], plan["profile"]
    bm, bn, bk = ir["block_mnk"]
    waves, staged = ir["waves_per_tg"], ir["staged"]
    m, n, k = p["m"], p["n"], p["k"]
    result = {}

    def record(key, applicable, state, reason, **evidence):
        result[key] = dict(applicable=bool(applicable), status=state if applicable else "inapplicable",
                           reason=reason, evidence=evidence)

    def gap(key, applicable, reason, otherwise, **evidence):
        record(key, applicable, "gap", reason if applicable else otherwise, **evidence)

    record("grid", True, "represented", "按输出覆盖划分 TG 和 wave", grid=ir["grid_mn"],
           wave_grid=ir["wave_grid_mn"], wave_mn=ir["wave_mn"], waves=waves, wgp=hw["wgp"])
    gap("persistent_grid", ir["grid"] > hw["wgp"], "IR 无跨任务循环，后端缺少下一任务状态恢复",
        "每 WGP 至多一个输出块", output_tiles=ir["grid"], wgp=hw["wgp"])
    gap("split_k", ir["tiles"] > 1, "算法未允许改变归约顺序，缺工作区与归并派发",
        "只有一个 K 块", tiles=ir["tiles"], output_tiles=ir["grid"], partial_bytes=m*n*4)
    packed = ir.get("pre_shuffle", "")
    record("input_layout", True, "represented", "输入物理布局由问题和预排契约共同确定",
           layout=p["layout"], ld=p["ld"], packed=packed, tile_k=bk)
    controls = plan["automatic"]["coverage"].get("pre_shuffle", {})
    for side in ("A", "B", "AB"):
        applicable = p["layout"] == "rcr" and k % bk == 0
        if not applicable:
            state, why = "inapplicable", "当前预排 ABI 需要 RCR 和完整 K 块"
        elif packed == side:
            state, why = "represented", "已冻结对应输入的 K 块打包"
        elif not request.get("pre_shuffle"):
            state, why = "disabled", "未请求 --pre-shuffle"
        elif side in controls.get(row["symbol"], {}):
            state, why = "alternative", "已为本方案生成独立布局对照"
        else:
            state, why = "alternative", "仅按搬运路径代表生成对照，当前候选采用其他布局"
        record("pre_shuffle_" + side, applicable, state, why, packed=packed,
               control=controls.get(row["symbol"], {}).get(side), tile_k=bk, k=k)
    record("lds_layout", staged, "represented", "按共享侧建模读写布局" if staged else "两侧直读",
           staged=staged, layout=ir["lds_layout"],
           bytes=ir["resources"].get("input_lds_B", ir["resources"]["lds_bytes"]))
    axis = ir.get("lds_pair_axis")
    possible = pair_axes(ir, plan["knowledge_manifest"]["controls"]["wave_pair_lds"])
    rejection = row["assessment"].get("wave_pair_lds")
    if axis:
        state, why = "represented", "冻结相邻片段交换，跨 wave 冲突改善仍需实测"
    elif not possible or waves % 2:
        state, why = "inapplicable", "需要偶数 wave 且共享侧有偶数个片段"
    elif not request.get("wave_pair_lds"):
        state, why = "disabled", "未请求 --wave-pair-lds"
    else:
        state, why = "rejected", rejection or "未获得配对所需的物理布局证明"
    record("wave_pair_lds", possible and waves % 2 == 0, state, why,
           waves=waves, available_axes=possible, axis=axis, assessment=rejection)
    structure = ir["schedule"]["structure"]
    record("data_prefetch", True, "represented", "真实输入请求与预取提示分开核算",
           tiles=ir["prefetch_tiles"], rings=ir.get("rings"), copy_slots=ir["copy_slots"])
    record("fragment_ready", True, "represented", "按冻结片段槽和提前量交接",
           depths=ir.get("fragment_depths", ir["fragment_sets"]), leads=structure.get("leads"))
    gap("producer_waves", waves > 1 and staged, "缺少专用搬运 wave 的角色与发布协议",
        "没有多 wave 共享搬运", waves=waves, staged=staged)
    inputs = dict(ld=p["ld"], mnk=[m, n, k], tile=[bm, bn, bk])
    gap("page_table_prefetch", True, "缺页粒度、首触驻留与翻译代价证据，IR 无页触达操作", "", **inputs)
    gap("gl2_prefetch", True, "已建模读带宽，未建模独立缓存提示的填充与驱逐，IR 无该提示", "",
        cache=hw.get("cache_scenario"), line_bytes=hw.get("line_bytes"), **inputs)
    record("scalar_prefetch", False, "inapplicable", "稠密 GEMM 契约未声明分块元数据流", abi=plan["abi"])
    options = row["assessment"].get("product_space")
    distance = ir.get("inst_prefetch_distance")
    record("instruction_prefetch", True, "represented" if distance else "disabled",
           "已冻结取指距离，缺链接后 PC 与热段覆盖证据" if distance else ("保留硬件默认取指作为对照" if options else "未请求 --inst-prefetch-distance"),
           distance=distance, tiles_per_round=ir["tiles_per_round"])
    layout = ir["resources"].get("operand_layout")
    record("register_layout", True, "represented" if layout else "gap",
           "按标定的操作数相对位置估算资源" if layout else "没有已冻结的操作数相对布局",
           layout=layout, vgprs=ir["resources"]["vgpr_est"])
    record("interleave", True, "downstream", "具体穿插、地址生命周期与等待由下游按真实 ISA 证明",
           instruction=ir["instruction"], core_operations=len(ir["phases"]["coreloop"]))
    output = ir["phases"]["epilogue"][0]["access"]
    record("direct_output", True, "represented", "最终输出归属和逻辑写回量已冻结，整核开销不参与稳态排名",
           width_B=output["width_B"], payload_B=output["payload_B"], ldc=p["ld"][2])
    # Uniform b64/b128 C coverage only. Base alignment and ABI overrides
    # still need a runtime guarantee. A mixed-width tail is a separate design.
    row_major = p["layout"][2] == "r"
    wm, wn = ir["wave_mn"]
    rm, rn = ir["wave_repeat_mn"]
    ldc = p["ld"][2]
    contiguous, tile, wave = (n, bn, wn) if row_major else (m, bm, wm)
    widths = [j for j in (2, 4) if all(x % j == 0 for x in (contiguous, tile, wave, ldc))]
    gap("vector_output", widths, "列出可整除的宽度，仍需基址对齐、同 lane 连续值和后端宽写证明",
        "连续维、片段起点或 LD 不支持统一自然对齐的宽写，需混合宽度或标量回退",
        contiguous=contiguous, tile=tile, wave=wave, ldc=ldc, width_B=[4*j for j in widths],
        full_tile_wave_stores={str(4*j): bm*bn//(32*j) for j in widths if bm*bn % (32*j) == 0})
    wmma = wm == 16*rm and wn == 16*rn
    permute = [j for j in widths if row_major and wmma and rn % j == 0]
    gap("output_permutation", permute,
        "按 K 打包不改变输出列，缺跨片段列置换 ABI 和反向坐标映射",
        "当前行向 WMMA 布局不能按对齐宽度完整分组列片段",
        column_fragments=rn, ldc=ldc, packed=packed, columns_per_lane=permute)
    gap("lane_exchange", permute, "半 wave 分组可覆盖完整列片段，缺源 lane 路由和宽写证明",
        "当前半 wave 行向交换不能完整覆盖，混合宽度需单独证明",
        wave=ir["wave_mn"], groups=[dict(lanes=j, peer_values=j-1, fragments=rn//j) for j in permute])
    # Even when the full output does not fit, stripes may fit. The capacity
    # estimate excludes padding and assumes all input users have released LDS.
    capacity = hw["lds_per_block"]
    payload = bm*bn*4
    fragment = (wm//rm)*(wn//rn)*4
    gap("lds_output", capacity >= fragment,
        ("整块容量可容纳" if payload <= capacity else "需分段转排") +
        "，缺输入槽释放、同步与重排证明，未计填充",
        "单个计算片段也超出 LDS 容量，需更细切分",
        full_tile_bytes=payload, fragment_bytes=fragment, lds_limit=capacity,
        minimum_passes=(payload + capacity - 1)//capacity, additional_lds_traffic_B=2*payload,
        input_lds=ir["resources"].get("input_lds_B", ir["resources"]["lds_bytes"]))
    if options:
        available = options["outputs"]
        routes = [r for r in available if r["route"] == "lds"]
        wb = ir.get("writeback")
        if wb:
            if wb.get("n_permutation"):
                record("output_permutation", True, "represented",
                       ("B 搬入侧 N16 置换，LDS 连续回读，每 lane 发布两个 B128"
                        if wb.get("b_permute_at") == "global_copy" else
                        "B 消费侧 N16 置换与转置 WMMA 抵消，每 lane 发布两个 B128"),
                       n_permutation=16, wmma_sources=["B", "A"], scatter=wb["scatter_index"])
            j = wb["width_B"] // 4
            record("direct_output", True, "alternative", "采用 LDS 转排，对照为直接写", ldc=ldc)
            record("lds_output", True, "represented", "释放输入后在独占区转排，按行读取连续输出",
                   **result["lds_output"]["evidence"], layout=wb)
            record("vector_output", any(r["width_B"] > 4 for r in routes),
                   "represented" if j > 1 else "alternative",
                   f"同 lane 获得连续 {j} 列" if j > 1 else "经 LDS 回读单个元素，作为转排开销对照",
                   ldc=ldc, width_B=[wb["width_B"]], alignment_B=wb["alignment_B"])
        elif routes:
            for key in ("lds_output", "vector_output"):
                if result[key]["applicable"]:
                    result[key].update(status="alternative", reason="保留直接写作为对照")
        for key in ("vector_output", "lds_output"):
            result[key]["evidence"]["options"] = available
        result["instruction_prefetch"]["evidence"]["options"] = options["distances"]
    # Archives created before matched controls froze the status text too.
    elif wb := ir.get("writeback"):
        control = plan["knowledge_manifest"]["controls"].get("lds_store_b128")
        if not control or any(wb.get(k) != v for k, v in control.items()):
            raise ValueError("Knowledge LDS 宽写契约与设计不一致")
        record("direct_output", True, "disabled", "选择经 LDS 转排，直接写回仅作对照",
               payload_B=output["payload_B"], ldc=ldc)
        record("vector_output", True, "represented", "经片段转排后同 lane 获得连续四列，C 基址须按 16 B 对齐",
               ldc=ldc, width_B=[wb["width_B"]], alignment_B=wb["alignment_B"],
               full_tile_wave_stores=payload//(32*wb["width_B"]))
        record("lds_output", True, "represented", "输入 LDS 全部释放后再按 wave 独占片段，片内跨 lane 重排",
               **result["lds_output"]["evidence"], layout=wb)
    elif ("lds_store_b128" in plan["knowledge_manifest"]["controls"]
          and p.get("dtype") == "fp16" and p["layout"] == "rcr" and "rings" in ir and 4 in widths
          and not (m % bm or n % bn or k % bk) and wmma and waves * fragment <= capacity):
        for key in ("lds_output", "vector_output"):
            legacy = "lds_store_b128".replace("_", "-")
            result[key].update(status="disabled", reason=f"可经 LDS 转排后统一宽写，未请求 --{legacy}")
    gap("edge_output", m % bm or n % bn, "需要后端逐段掩码与 padding 验证，不能沿用整块写回",
        "M、N 均为整块", remainder=[m % bm, n % bn])
    return result


def attach(plan, manifest):
    """Freeze the evaluated evidence, including controls absent from the queue."""
    plan["knowledge_manifest"] = manifest
    plan["automatic"]["knowledge_sha256"] = frozen_digest(manifest)
    for row in plan["candidates"]:
        row["knowledge_review"] = review(row, plan)
        if set(row["knowledge_review"]) != set(manifest["strategies"]):
            raise ValueError("Knowledge 策略清单缺少对应的设计检查")


def validate(plan):
    manifest = plan.get("knowledge_manifest")
    stamp = plan["automatic"].get("knowledge_sha256")
    version = plan.get("schema_version")
    if (version == 1 and manifest is None and stamp is None
            and all("knowledge_review" not in r for r in plan["candidates"])):
        # Replay only. Physical allocation is revalidated by the legacy backend.
        for row in plan["candidates"]:
            if "epilogue_choices" not in row:
                continue
            old = row["epilogue_choices"]
            if (not isinstance(old, list) or len(old) not in (1, 2)
                    or any(not isinstance(x, dict) or type(x.get("eligible")) is not bool for x in old)
                    or not old[0]["eligible"]
                    or [x.get("policy") for x in old] != ["serial", "independent_rows"][:len(old)]):
                raise ValueError("旧计划写回策略无效")
        return
    if version != 2 or not manifest or frozen_digest(manifest) != stamp:
        raise ValueError("Knowledge 策略清单摘要不一致")
    check_controls(manifest)
    for row in plan["candidates"]:
        expected = review(row, plan)
        if ("epilogue_choices" in row or set(expected) != set(manifest["strategies"])
                or frozen_digest(row.get("knowledge_review")) != frozen_digest(expected)):
            raise ValueError("Knowledge 审查摘要与冻结设计不一致")


def report(plan):
    if "knowledge_manifest" not in plan:
        return []
    lines = ["### Knowledge · 交接策略核对", "",
             "计数只含验证队列内已冻结的机制。其余各项按原因汇总，证据见 plan 中各候选的 knowledge_review。",
             "设计交接不代表真机已支持或已提速。", "",
             "| 策略 | 依据 | 入队数 | 未入队原因 |", "|---|---|---:|---|"]
    queue = set(plan["validation_order"])
    for key, (name, heading) in plan["knowledge_manifest"]["strategies"].items():
        checks = [r["knowledge_review"][key] for r in plan["candidates"] if r["symbol"] in queue]
        count = sum(x["status"] == "represented" for x in checks)
        reasons = sorted({str(x["reason"]) for x in checks if x["status"] != "represented"})
        lines.append(f"| `{key}` | {name} · {heading} | {count}/{len(checks)} | {'、'.join(reasons) or '—'} |")
    return lines + [""]
