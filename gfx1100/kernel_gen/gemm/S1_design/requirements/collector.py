"""Bind calibration requirements to actual path families before budgeting."""

from collections import Counter
from functools import lru_cache
from math import ceil

from gemm_memory import global_widths
from hardware import PROFILE, TRACE_WAVES
from requirements.registry import base, full_contract, need, requirements


@lru_cache(maxsize=2048)
def signature(p, waves, staged, packed=False):
    layout = "xor16" if staged else "none"
    widths = global_widths(p.dtype, p.layout, p.ld, p.k, "AB" if packed else staged)
    return p.dtype, waves, staged, layout, widths


@lru_cache(maxsize=512)
def by_path(specs, packed=False):
    return Counter((x.staged, packed or bool(x.fragment_depths)) for x in specs)


def action(snap, req):
    probe = req.probe
    if probe == "issue_trace" and dict(req.conditions).get("waves_per_tg") not in TRACE_WAVES:
        return "extend_existing_probe"
    if req.operation in ("geometry", "clock", "lds_allocation", "peak_reference") or probe == "profile":
        return "verify_profile"
    capture = snap.captures.get(probe)
    if isinstance(capture, dict) and "report" in capture and not capture.get("samples"):
        return "extract_existing_capture"
    return "collect_existing_probe"


def fallback(snap, req, waves):
    """Only allow alternatives already implemented by gemm_ops."""
    field = req.field
    c = dict(req.conditions)
    if field.startswith("wmma_tg_cycles."):
        key = "math_wave_cycles." + c["isa"]
        if snap.profile.get("simds_per_wgp") and snap.lookup(key)[0]:
            scale = ceil(waves / snap.profile["simds_per_wgp"])
            return key, scale, "单 wave 或 4-wave 周期 × ceil(waves/SIMD数)"
    if req.operation.startswith("ds_") and waves:
        op = c["direction"] + str(c["width_B"])
        if field.startswith("lds_issue."):
            return ("lds_read_GBs" if op == "read4" else "lds_stream_GBs." + op), 1, "仅用持续带宽"
        if req.unit == "GB/s":
            path = "instructions" if waves == 4 else f"other_waves.{waves}"
            return f"lds_issue.{path}.{op}.period", 1, "仅用同宽同方向同 wave 数的周期换算带宽"
    return None, 1, None


class Scope:
    def __init__(self, snapshot, query=None, check_only=False):
        self.snap = snapshot
        self.query = query
        self.check_only = check_only
        self.inventory = {}
        self.requests = {}
        self.groups = {}
        self.search_groups = []
        self.caches = ()
        if query is not None:
            self.caches = tuple(
                sorted(
                    {
                        query["cache"],
                        *(
                            s["cache"]
                            for s in query["scenarios"].values()
                            if isinstance(s, dict) and s.get("cache") in ("dram", "gl2", "mall")
                        ),
                    }
                )
            )
        if snapshot.fatal:
            self.add(need("profile", "snapshot", "profile", "JSON"), "all")
        if query is not None:
            self.scenario_fields = {
                key
                for settings in query["scenarios"].values()
                if isinstance(settings, dict)
                for key in settings
                if key.endswith("_GBs") and key in PROFILE and key not in snapshot.profile
            }
        else:
            self.scenario_fields = set()
        if query is None:
            for req in full_contract():
                self.add(req, "snapshot")

    def add(self, req, gid, waves=None):
        snap = self.snap
        field = req.field
        value, source = snap.lookup(field)
        if self.query is None and field.startswith("math_wave_cycles."):
            value, source = snap.compute.get(field, (None, None))
        info = dict(
            field=field,
            operation=req.operation,
            probe=req.probe,
            unit=req.unit,
            conditions=dict(req.conditions),
        )
        row = self.inventory.setdefault(
            req.id,
            dict(
                id=req.id,
                **info,
                value=value,
                source=source,
                groups=[],
                status=source.split(".")[0] if source else "missing",
            ),
        )
        row["groups"].append(gid)
        notes = list(snap.errors.get(field, ()))
        if req.probe != field:
            notes.extend(snap.errors.get(req.probe, ()))
        if req.probe == "issue_trace":
            notes += snap.errors.get("issue_trace." + str(dict(req.conditions)["waves_per_tg"]), [])
        alt = None
        if value is None:
            key, factor, basis = fallback(snap, req, waves)
            if key and snap.lookup(key)[0]:
                v, path = snap.lookup(key)
                alt = dict(field=key, value=v * factor, source=path, basis=basis)
            kind = (
                "invalid"
                if notes and field not in snap.absent
                else ("missing_coverage" if req.conditions else "missing")
            )
            row["status"] = kind
        elif field == "scalar_read_GBs" and dict(req.conditions).get("width_B", 4) < 4:
            kind = "missing_coverage"
            alt = dict(field=field, value=value, source=source, basis="1/2 B 访问以 4 B 标量带宽替代")
        elif source.startswith(("base_parameters.", "historical.")) and (
            req.probe == "lds_residency"
            or field in ("lds_read_GBs", "chase_cycles.LDS")
            or (notes and req.probe == "bandwidth")
        ):
            kind = "invalid" if notes else "missing"
            alt = dict(field=field, value=value, source=source, basis="使用快照基础值")
        else:
            return True
        rid = req.id
        if req.unit == "GB/s" and req.operation.startswith("ds_") and waves:
            rid += f"/waves_per_tg={waves}"
            info["conditions"]["waves_per_tg"] = waves
        act = action(snap, req)
        if field == "scalar_read_GBs" and dict(req.conditions).get("width_B", 4) < 4 and value is not None:
            act = "extend_existing_probe"
        request = self.requests.setdefault(
            rid,
            dict(
                id=rid,
                **info,
                kind=kind,
                priority="P2" if alt else "P0",
                action=act,
                groups=[],
                evidence=notes,
                alternative=alt,
                measurement=f"{field} ({req.unit})",
                impact="近似估价" if alt else "无法按契约评估",
                sensitivity="unknown",
            ),
        )
        request["groups"].append(gid)
        return alt is not None

    def group(self, key):
        if key not in self.groups:
            dtype, waves, staged, layout, widths = key
            gid = f"g{len(self.groups) + 1}"
            needed = list(requirements(*key, self.caches))
            needed.extend(base(f) for f in sorted(self.scenario_fields - {r.field for r in needed}))
            ready = [self.add(r, gid, waves) for r in needed]
            self.groups[key] = dict(
                id=gid,
                dtype=dtype,
                waves_per_tg=waves,
                staged=staged,
                lds_layout=layout,
                global_widths_B=widths,
                caches=self.caches,
                eligible=not self.snap.fatal and all(ready),
                combinations=0,
                candidates=[],
            )
        return self.groups[key]

    def admit(self, p, t, staged, count=1, packed=False):
        key = signature(
            p,
            t.waves_m * t.waves_n,
            staged,
            packed,
        )
        group = self.group(key)
        group["combinations"] += count
        return group["eligible"]

    def filter(self, p, t, specs, *, packed=False):
        denied = {path for path, n in by_path(specs, packed).items() if not self.admit(p, t, path[0], n, path[1])}
        if not denied:
            return specs
        if len(denied) == len(by_path(specs, packed)):
            return ()
        return tuple(s for s in specs if (s.staged, packed or bool(s.fragment_depths)) not in denied)

    def bind(self, cid, ir):
        p = ir["problem"]
        key = (
            p["dtype"],
            ir["waves_per_tg"],
            ir.get("staged", "AB" if ir.get("lds_slots") else ""),
            ir["lds_layout"],
            global_widths(
                p["dtype"],
                p["layout"],
                p["ld"],
                p["k"],
                "AB" if ir.get("fragment_depths") else ir["staged"],
            ),
        )
        self.groups[key]["candidates"].append(cid)
