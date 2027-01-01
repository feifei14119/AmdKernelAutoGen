from .core import Prediction, read, sha


class NullModel:
    identity = "null"

    def predict(self, instructions):
        return Prediction("unsupported", None, "ATT ticks", "no profile")


class SteadyModel:
    """Read-only adapter to the frozen gpu_sim_prob steady_throughput.json."""

    def __init__(self, path):
        self.params = read(path)["parameters"]
        self.identity = sha(path)

    def predict(self, instructions):
        matrix = [x for x in instructions if x.kind == "wmma"]
        if not matrix:
            return NullModel().predict(instructions)
        unknown = Prediction(
            "partial", None, "ATT ticks", "mixed, dependent or uncalibrated sequence"
        )
        key = matrix[0].op.removeprefix("v_")
        param = self.params.get(key, {})
        if not param.get("identified") or len(matrix) < 2:
            return unknown
        window, vals, counts = False, [], []
        mregs = set(matrix[0].reads + matrix[0].writes) - {"exec"}
        for x in instructions:
            if x.kind == "wmma":
                if (
                    x.text != matrix[0].text
                    or len(x.reads) < 24
                    or not set(x.writes) <= set(x.reads)
                ):
                    return unknown
                if window:
                    counts.append(len(vals))
                window, vals = True, []
            elif x.op == "v_add_f32" and window:
                regs = set(x.reads + x.writes) - {"exec"}
                if (
                    regs & mregs
                    or set(x.reads) & set(x.writes)
                    or any(
                        set(x.writes) & set(y.reads + y.writes) or set(x.reads) & set(y.writes)
                        for y in vals
                    )
                ):
                    return unknown
                vals.append(x)
            else:
                return unknown
        if len(set(counts)) != 1 or counts[0] > 16 or len(vals) not in (0, counts[0]):
            return unknown
        k = counts[0]
        gap = param["bare"] + (param["mixed_overhead"] + k * param["valu_service"] if k else 0)
        return Prediction(
            "supported", gap, "ATT ticks", "repeated form only, conditional steady interval"
        )


def local_prediction(model, instructions):
    """Only score the steady subwindow, never extrapolate to a kernel."""
    idx = [i for i, x in enumerate(instructions) if x.kind == "wmma"]
    if len(idx) < 2:
        return model.predict(instructions)
    return model.predict(instructions[idx[0] : idx[-1] + 1])
