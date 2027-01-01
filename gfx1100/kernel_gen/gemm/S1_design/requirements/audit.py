"""Read a snapshot without probing. Quarantine bad measurements independently."""

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

from hardware import (
    BASE,
    DS_OPS,
    DISPATCH_SOURCE,
    LDS_FIELDS,
    LDS_SOURCE,
    PROFILE,
    TRACE_DS,
    bandwidth_parameters,
    dispatch_us,
    issue_parameters,
    residency_parameters,
    trace_slope,
)


def get(mapping, path):
    for key in path.split("."):
        if not isinstance(mapping, dict):
            return None
        mapping = mapping.get(key)
    return mapping


def put(mapping, path, value):
    *prefix, key = path.split(".")
    for part in prefix:
        mapping = mapping.setdefault(part, {})
    mapping[key] = value


def clean(value):
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(x) for x in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


class Snapshot:
    def __init__(self, path):
        self.path = Path(path)
        self.profile = {"sources": {}}
        self.source = {}
        self.absent = set()
        self.compute = {}
        self.errors = defaultdict(list)
        self.captures = {}
        self.digest = None
        self.fatal = False
        try:
            raw = self.path.read_bytes()
            self.digest = hashlib.sha256(raw).hexdigest()
            record = json.loads(raw)
        except (OSError, ValueError) as exc:
            self.fail("profile", str(exc))
            return
        if (
            not isinstance(record, dict)
            or record.get("base") != BASE
            or type(record.get("profile_version")) is not int
            or record.get("profile_version") not in (1, 2)
        ):
            self.fail("profile", f"需要 {BASE} v1/v2 快照")
            return
        self.captures = record.get("captures")
        if not isinstance(self.captures, dict):
            self.fail("captures", "缺少采集记录字典")
            self.captures = {}
        base = PROFILE if record["profile_version"] == 1 else record.get("base_parameters")
        if not isinstance(base, dict):
            self.fail("base_parameters", "缺少基础参数表")
            base = {}
        self.profile["calibration"] = clean(
            dict(base=BASE, profile_version=record["profile_version"], captures=self.captures)
        )
        if "sensitivity_scenarios" in record:
            self.profile["sensitivity_scenarios"] = clean(record["sensitivity_scenarios"])
        if isinstance(base.get("sources"), dict):
            self.profile["sources"].update(clean(base["sources"]))
        else:
            self.errors["sources"].append("缺少基础参数来源")
        prefix = "historical" if base is PROFILE else "base_parameters"
        for key, default in PROFILE.items():
            if key == "sources":
                continue
            keys = [key + "." + k for k in default] if isinstance(default, dict) else [key]
            for field in keys:
                value = get(base, field)
                if field == "card":
                    if not isinstance(value, str) or not value:
                        self.errors[field].append("缺少设备名称")
                        continue
                    self.profile[field] = value
                    self.source[field] = prefix + "." + field
                else:
                    self.accept(field, value, prefix + "." + field, integer=type(default) is int)
        for key in ("wave", "wgp"):
            if self.profile.get(key) != PROFILE[key]:
                self.fail(key, f"目标需要 {key}={PROFILE[key]}")
                self.profile.pop(key, None)
        card = self.profile.get("card", "").lower()
        if "gfx" in card and "gfx1100" not in card:
            self.fail("card", "目标架构不匹配，需要 gfx1100")
            del self.profile["card"]
        self.read_captures()
        self.profile["sources"].update(self.source)

    def fail(self, key, reason):
        self.errors[key].append(reason)
        self.fatal = True

    def accept(self, field, value, source, integer=False):
        if value is None:
            self.absent.add(field)
            self.errors[field].append(f"{source} 缺失")
            return
        if (
            type(value) not in (int, float)
            or (integer and type(value) is not int)
            or value <= 0
            or value > 1e100
            or not math.isfinite(value)
        ):
            self.errors[field].append(f"{source} 需要有限正" + ("整数" if integer else "数"))
            return
        put(self.profile, field, value)
        self.source[field] = source

    def samples(self, name):
        capture = self.captures.get(name)
        if capture is None:
            return {}
        if not isinstance(capture, dict):
            self.errors[name].append("采集记录须为对象")
            return {}
        data = capture.get("samples")
        if not isinstance(data, dict):
            if "report" not in capture:
                self.errors[name].append("缺少结构化 samples")
            return {}
        if name in ("compute", "gl1", "lds", "bandwidth"):
            d = data.get("device")
            if (
                not isinstance(d, dict)
                or str(d.get("arch")).split(":")[0] != "gfx1100"
                or d.get("warp") != 32
                or d.get("multiprocessor" if name == "compute" else "mp") != 48
            ):
                self.errors[name].append("设备不匹配，需 gfx1100、wave32、48 WGP")
                return {}
        return data

    def rows(self, data, key, probe):
        values = data.get(key, [])
        if not isinstance(values, list):
            self.errors[probe].append(f"{key} 须为数组")
            return
        for i, row in enumerate(values):
            if isinstance(row, dict):
                yield row, f"captures.{probe}.samples.{key}[{i}]"
            else:
                self.errors[probe].append(f"{key}[{i}] 格式错误")

    def read_captures(self):
        if "operand_layout" in self.captures:
            from operand_profile import reduce_layout
            try:
                self.profile["operand_layout"] = reduce_layout(
                    self.captures["operand_layout"], self.profile["wmma_issue_cycles"]
                )
                self.source["operand_layout"] = "captures.operand_layout"
            except (ValueError, TypeError, KeyError, OverflowError) as error:
                self.errors["operand_layout"].append(str(error))
        if "dispatch" in self.captures:
            try:
                self.accept("dispatch_us", dispatch_us(self.captures["dispatch"]),
                            DISPATCH_SOURCE)
            except ValueError as error:
                self.profile.pop("dispatch_us", None)
                self.source.pop("dispatch_us", None)
                self.errors["dispatch_us"].append(str(error))
        old = self.samples("dependency")
        if old:
            if (str(old.get("arch")).split(":")[0], old.get("wave"), old.get("unit")) != (
                "gfx1100",
                32,
                "GFX cycles",
            ):
                self.errors["dependency"].append("设备或周期单位不匹配")
            else:
                for key, group in (
                    ("lds_completion", "lds_completion_cycles"),
                    ("acc_reuse", "acc_reuse_cycles"),
                ):
                    if isinstance(old.get(key), dict):
                        for k, v in old[key].items():
                            if "." in k:
                                continue
                            self.accept(group + "." + k, v, f"captures.dependency.samples.{key}.{k}")
        if "lds_residency" in self.captures:
            try:
                fields = residency_parameters(self.captures["lds_residency"])
            except ValueError as exc:
                self.errors["lds_residency"].append(str(exc))
            else:
                for field in LDS_FIELDS:
                    self.accept(field, fields[field], LDS_SOURCE, integer=True)
                    self.errors.pop(field, None)
                    self.absent.discard(field)
        lds = self.samples("lds")
        if lds:
            for key, field in (("chip.gbps", "lds_read_GBs"), ("lat.cycles", "chase_cycles.LDS")):
                self.accept(field, get(lds, key), "captures.lds.samples." + key)
            for name, group, metric in (
                ("completion", "lds_completion_cycles", "cycles"),
                ("stream", "lds_stream_GBs", "gbps"),
                ("barrier", "barrier_cycles", "cycles"),
            ):
                for row, path in self.rows(lds, name, "lds"):
                    if name == "barrier":
                        key = str(row.get("waves"))
                        valid = key in {str(x) for x in range(1, 33)}
                    else:
                        key = f"{row.get('op')}{row.get('width_B')}"
                        valid = key in TRACE_DS
                    if not valid:
                        self.errors["lds"].append(path + " 的方向、宽度或 wave 数错误")
                        continue
                    self.accept(group + "." + key, row.get(metric), path + "." + metric)
        gl1 = self.samples("gl1")
        if gl1:
            bw = gl1.get("bw")
            # Early snapshots may not include the experiment metadata. Reject explicit mismatches.
            expected = {"working_set_B": 128 * 1024, "load_B": 16}
            if isinstance(bw, dict) and any(bw.get(k, v) != v for k, v in expected.items()):
                self.errors["gl1_read_GBs"].append("需要 128 KiB 热工作集、16 B 读取")
            else:
                self.accept("gl1_read_GBs", get(gl1, "bw.gbps"), "captures.gl1.samples.bw.gbps")
        for row, path in self.rows(self.samples("compute"), "rows", "compute"):
            isa = row.get("isa")
            if not isinstance(isa, str) or not isa or "." in isa:
                self.errors["compute"].append(path + " 缺少指令名")
                continue
            for key, group in (
                ("single_wave_cycles_per_inst", "math_wave_cycles"),
                ("acc_reuse_cycles", "acc_reuse_cycles"),
            ):
                if key in row:
                    field = group + "." + isa
                    self.accept(field, row[key], path + "." + key)
                    if group == "math_wave_cycles":
                        self.compute[field] = self.lookup(field)
        bw = self.samples("bandwidth")
        if bw:
            try:
                values = bandwidth_parameters(
                    bw, bw["device"], diagnose=lambda k, v: self.errors[k].append(v)
                )
                for field, (value, i) in values.items():
                    self.accept(field, value, f"captures.bandwidth.samples.rows[{i}].gbps")
            except (TypeError, ValueError, KeyError, OverflowError, AttributeError) as exc:
                self.errors["bandwidth"].append(str(exc))
        trace = self.samples("issue_trace")
        if not trace:
            return
        extended = "quality" in trace or "other_waves" in trace
        other = trace.get("other_waves", {})
        if not isinstance(other, dict):
            self.errors["issue_trace"].append("other_waves 须为对象")
            other = {}
        for key, group in [("4", trace), *sorted(other.items())]:
            try:
                n = int(key)
                if (
                    str(n) != key
                    or n < 1
                    or n > 32
                    or not isinstance(group, dict)
                    or (n == 4 and group is not trace)
                ):
                    raise ValueError("wave 数或记录格式无效")
                math_tg, curves = issue_parameters(group, n, extended=extended)
                path = "captures.issue_trace.samples" + ("" if n == 4 else ".other_waves." + key)
                for isa, value in math_tg.items():
                    if n == 4:
                        self.accept("math_wave_cycles." + isa, value, path + ".rows." + isa)
                    else:
                        self.accept("wmma_tg_cycles." + key + "." + isa, value, path + ".rows." + isa)
                root = "lds_issue.instructions" if n == 4 else "lds_issue.other_waves." + key
                put(self.profile, root, curves["instructions"])
                if n == 4:
                    put(self.profile, "lds_issue.waves_per_tg", 4)
                for op in curves["instructions"]:
                    self.source[root + "." + op + ".period"] = path + ".rows." + op
                if n == 1 and extended:
                    for op in sorted(TRACE_DS - DS_OPS):
                        value = trace_slope(group["rows"][op + "_wait"], 32, "shader_ticks")
                        self.accept("lds_completion_cycles." + op, value, path + ".rows." + op + "_wait")
            except (ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError) as exc:
                self.errors["issue_trace." + key].append(str(exc))

    def lookup(self, field):
        if field.startswith("wmma_tg_cycles.4."):
            alt = "math_wave_cycles." + field.split(".", 2)[2]
            if self.source.get(alt, "").startswith("captures.issue_trace."):
                field = alt
            else:
                return None, None
        return get(self.profile, field), self.source.get(field)
