"""Read-only launch/wave32 FP16 queue adapter. Unknown memory timing stays unknown."""

from pathlib import Path
from gpu_sim.api import model_id
from gpu_sim.profile import load

from ..core import digest, read, require, sha
from ..isa import FP16_WMMA
from ..models import NullModel, SteadyModel


class Profile:
    def __init__(
        self, directory=None, *, device=None, cache="GL2", waves=4, groups=1, active_wgps=1
    ):
        self.device = device
        self.launch = dict(cache=cache, waves=waves, groups=groups, active_wgps=active_wgps)
        self.info = {
            "coverage": "unsupported",
            "identity": "null",
            "reason": "profile disabled or missing",
        }
        self.params = {}
        self.mixed = {}
        self.model = NullModel()
        if device is not None:
            self.info = dict(
                coverage="partial",
                identity=digest(device),
                gpu_sim=model_id(),
                profile=digest(device),
                launch=self.launch,
            )
        if not directory:
            return
        root = Path(directory)
        names = ["steady_throughput", "model_revision_v3", "wmma_queue_v3", "wmma_hazard"]
        paths = {n: root / (n + ".json") for n in names}
        if not all(p.is_file() for p in paths.values()):
            return
        steady, revision, queue, hazard = [read(p) for p in paths.values()]
        key = FP16_WMMA[2:]
        require(
            queue["schema"] == "wmma-queue-validation/3" and key in hazard["launch"],
            "profile dialect",
        )
        if self.device is None:
            self.device = load()
        self.params = revision["after_params"]
        self.q = self.params["issue_queue"]
        param = steady["parameters"][key]
        require(
            param["identified"]
            and self.q["enabled"]
            and self.q["capacity"] > 0
            and param["bare"] > 0,
            "invalid calibration",
        )
        self.service = param["bare"]
        self.model = SteadyModel(paths["steady_throughput"])
        fingerprints = {n: sha(p) for n, p in paths.items()}
        path = root / "wmma_lds.json"
        if path.exists():
            data = read(path)
            require(
                data["schema"] == "wmma-lds/1"
                and data["unit"] == "ATT ticks"
                and data["target"] == "gfx1100"
                and data["source"] == "measured ATT"
                and data["wave_size"] == 32
                and data["op"] == FP16_WMMA
                and data["lds_bytes"] == 65536,
                "incompatible mixed probe",
            )
            for row in data["cases"]:
                key = row["threads"], row["order"]
                require(
                    key not in self.mixed
                    and key[0] in (32, 128)
                    and set(key[1]) <= {"D", "M"}
                    and row["iteration_interval"]["median"] > 0,
                    "invalid mixed case",
                )
                self.mixed[key] = row
            fingerprints["wmma_lds"] = sha(path)
        rnd = revision["after"]["random"]
        self.info = dict(
            identity=digest(fingerprints),
            gpu_sim=model_id(),
            profile=digest(self.device),
            launch=self.launch,
            files=fingerprints,
            target="gfx1100 wave32 launch",
            op=FP16_WMMA,
            coverage="partial",
            status=steady["status"],
            service=self.service,
            queue=self.q,
            steady={k: steady["holdout"][k] for k in ["cases", "scored", "exact"]},
            f16=queue["counts"]["validation/f16"],
            random=dict(rows=rnd[2], exact=rnd[3]),
            measured_windows=len(self.mixed),
            reason="Mixed-loop references have fixed operands. VMEM interactions, barrier arrival, waits and multi-wave contention remain partial.",
        )

    def lookup(self, pattern, threads):
        return self.mixed.get((threads, pattern))

    def score(self, code):
        """Historical ATT diagnostic only, never compare this with sclk."""
        pred = self.model.predict(code)
        if pred.interval is not None:
            return dict(coverage=pred.coverage, interval=pred.interval, unit=pred.unit, priority=0)
        if self.info["identity"] == "null" or not any(x.op == FP16_WMMA for x in code):
            return dict(coverage="unsupported", interval=None, priority=0)
        return dict(coverage="partial", interval=None, priority=0, usage="diagnostic_only")
