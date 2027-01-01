"""CPU-only contract checks for the standalone fixed-shape timer."""
from pathlib import Path
import csv
import json

import pytest

from S6_bench.external import fixed


def test_problem_inventory_arguments():
    problems = fixed.S6.parents[2] / "mlop/gemm/llm_study/problems.csv"
    with problems.open() as rows:
        for problem in csv.DictReader(rows):
            args = fixed.options(["--mnk", *(problem[d] for d in "mnk"),
                                  "--ld", *(problem["ld" + x] for x in "abc"),
                                  "--dtype", problem["dtype"], "--layout", problem["layout"],
                                  "--output", problem["output"], "--out", "unused"])
            assert [args.dtype, args.layout, args.output] == [
                problem[key] for key in ("dtype", "layout", "output")]
            assert args.ld == [int(problem["ld"+x]) for x in "abc"]


def test_rotation_only_counts_logical_inputs():
    spec = fixed.rotation([128, 896, 896], "fp16", 1024)
    assert spec["exceeds_twice_mall"]
    assert spec["intervening_ab_bytes"] == (spec["ring"]-1) * 2 * (128+896) * 896
    assert spec["warm"] >= 128 and spec["warm"] % spec["ring"] == 0
    short = fixed.rotation([32, 1, 1], "fp32", 1024)
    assert short["ring"] == 1024 and not short["exceeds_twice_mall"]
    assert short["intervening_ab_bytes"] == 1023 * 4 * 33


@pytest.mark.parametrize("invalid", [
    ["--ld", "895", "896", "128"], ["--ld", "896", "895", "128"],
    ["--ld", "896", "896", "127"], ["--ring-cap", "1"],
    ["--output", "bf16"], ["--ours-only"], ["--llama", "--layout", "rrr"],
    ["--llama", "--dtype", "fp32"], ["--llama", "--ld", "896", "896", "136"],
    ["--rounds", "0"], ["--candidate", "hipblas", __file__, "entry", "1", "32"],
])
def test_argument_guards(invalid):
    with pytest.raises(SystemExit):
        fixed.options(["--mnk", "1", "128", "896", "--out", "unused", *invalid])


@pytest.mark.parametrize("extra,names", [
    (["--ours-only"], ["asm"]),
    (["--llama"], ["asm", "hipblas", "rocwmma", "llama.cpp"]),
    (["--dtype", "fp32"], ["asm", "hipblas"]),
    (["--layout", "rrr", "--output", "fp16"], ["asm", "hipblas", "rocwmma"]),
])
def test_cli_writes_verified_interleaved_samples(tmp_path, monkeypatch, extra, names):
    co = tmp_path / "kernel.co"
    co.write_bytes(b"test")
    monkeypatch.setattr(fixed, "build", lambda path, llama: (co, {}))

    def mock_timer(cmd, stdout, stderr, check):
        assert check
        assert cmd[1:4] == ["1", "128", "896"]
        assert cmd[11:14] == ["896", "128" if "rrr" in extra else "896", "128"]
        assert cmd[15:] == [str(co), "main", "16", "64"]
        Path(cmd[10]).write_text("mock")
        Path(cmd[10]+".verification").write_text("".join(
            f"{i} 0 0\n" for i in range(len(names))))
        print("round,arm,us", file=stdout)
        for r in range(2):
            for j in range(len(names)):
                arm = (r+j) % len(names)
                print(f"{r},{arm},{1+arm+r}", file=stdout)

    monkeypatch.setattr(fixed.subprocess, "run", mock_timer)
    fixed.main(["--mnk", "1", "128", "896", "--out", str(tmp_path), "--rounds", "2",
                "--candidate", "asm", str(co), "main", "16", "64", *extra])
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["index"] == names
    assert summary["verified"] and summary["candidates"]["asm"]["sha256"] == fixed.digest(co)
    for i, name in enumerate(names):
        arm = summary["arms"][name]
        assert arm["samples_us"] == [1+i, 2+i] and arm["median_us"] == 1.5+i
        assert arm["checked"] == 256


@pytest.mark.parametrize("bad", ["0", "-1", "inf", "nan"])
def test_invalid_samples_do_not_rank(bad):
    with pytest.raises(ValueError):
        fixed.summarize([dict(round="0", arm="0", us=bad)], ["arm"], 1, [2, 2, 2])


def test_failed_launch_has_unrankable_diagnostics(tmp_path, monkeypatch, capsys):
    co = tmp_path / "kernel.co"
    co.write_bytes(b"test")
    monkeypatch.setattr(fixed, "build", lambda path, llama: (co, {}))
    message = "hipStreamSynchronize(s) failed (700) stage=warmup arm=0 round=3 slot=-1 warm_graph=1"

    def fail(cmd, stdout, stderr, check):
        print(message, file=stderr)
        print("round,arm,us\n0,0,0.123", file=stdout)
        raise fixed.subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(fixed.subprocess, "run", fail)
    argv = ["--mnk", "48", "128", "80", "--out", str(tmp_path), "--ours-only",
            "--candidate", "asm", str(co), "main", "16", "64"]
    with pytest.raises(fixed.subprocess.CalledProcessError):
        fixed.main(argv)
    failure = json.loads((tmp_path / "failure.json").read_text())
    assert not failure["verified"] and failure["index"] == ["asm"]
    assert message in failure["stderr"] and message in capsys.readouterr().err
    assert failure["candidates"]["asm"]["sha256"] == fixed.digest(co)
    assert not (tmp_path / "samples.csv").exists() and not (tmp_path / "summary.json").exists()
    with pytest.raises(ValueError, match="new output directory"):
        fixed.main(argv)


def test_graph_lifecycle_and_timing_boundary():
    source = (fixed.HERE / "fixed.cpp").read_text()
    assert source.index("std::vector<Slot> slots") < source.index("hipModuleLaunchKernel")
    assert "0,s,q.args,nullptr" in source
    assert source.index("hipGraphExecDestroy") < source.index("hipGraphDestroy")
    reset = source.split("auto reset=", 1)[1].split("reset();", 1)[0]
    assert reset.index("hipMemcpyAsync") < reset.index("hipStreamSynchronize")
    warm = source.split('progress.stage="warmup"', 1)[1].split("hipEventRecord(begin,s)", 1)[0]
    assert warm.index("hipGraphLaunch") < warm.index("hipStreamSynchronize") < warm.index("warm_graph=-1")
    timed = source.split("hipEventRecord(begin,s)", 1)[1].split("hipEventRecord(end,s)", 1)[0]
    assert timed.count("hipGraphLaunch") == 1 and "Synchronize" not in timed


def test_guard_metadata_rejects_unknown_version():
    assert fixed.candidate_abi("unused","legacy") == "gemm9"
    with pytest.raises(ValueError,match="unsupported"):
        fixed.candidate_abi("unused","dense__b128_guard_v2")


def test_guarded_co_descriptor_and_abi(tmp_path,monkeypatch):
    from S3_asm.dense import LLVM, Problem, generate
    if not (LLVM/"clang").exists():
        pytest.skip("ROCm tools required")
    p = Problem(96,48,128,"bf16","fp32",136,136,52)
    records = generate(p,tmp_path,count=1,schedules=["row"])["candidates"]
    for c in records:
        _,co,symbol,*_=c["candidate"]
        if c["kind"]=="hip":
            assert fixed.candidate_abi(co,symbol)=="gemm9"
            continue
        assert fixed.candidate_abi(co,symbol)=="b128_guard_v1"
        # A stale entry may have the same ABI and otherwise valid metadata.
        old = tmp_path/"stale.co"
        entry = bytes.fromhex("1a0880b900000000")
        raw = Path(co).read_bytes()
        assert raw.count(entry)==1
        old.write_bytes(raw.replace(entry, bytes.fromhex("1a0880b902000000")))
        with pytest.raises(ValueError,match="SCHED_MODE"):
            fixed.candidate_abi(old,symbol)
        text = fixed.subprocess.check_output([LLVM/"llvm-readobj","--notes","--symbols",
                                              "--hex-dump=.rodata",co],text=True)
        for old,new,reason in [("b128_guard_v1","bad", "metadata"),("38000000","30000000","descriptor")]:
            monkeypatch.setattr(fixed.subprocess,"check_output",lambda *a,**kw:text.replace(old,new))
            with pytest.raises(ValueError,match=reason):
                fixed.candidate_abi(co,symbol)


def test_guard_checks_include_warmup_outside_events():
    source=(fixed.HERE/"fixed.cpp").read_text()
    warm=source.split('progress.stage="warmup"',1)[1].split('progress.stage="timed"',1)[0]
    assert warm.index("hipStreamSynchronize") < warm.index("check_guard()")
    timed=source.split("hipEventRecord(begin,s)",1)[1]
    assert timed.index("hipEventSynchronize(end)") < timed.index("check_guard()") < timed.index('printf("%d,%d,%.9f')
    assert source.count("hipMemsetAsync(flags,0,")==1


def test_sticky_rejection_slots(tmp_path):
    """Run the real marker reader on CPU with a synchronous copy stub."""
    import subprocess
    source = (fixed.HERE/"fixed.cpp").read_text()
    reader = source[source.index("    auto check_guard="):source.index("    // Keep all argument")]
    program = r"""
#include <cstring>
#include <cassert>
#include <string>
struct Marker { unsigned x,y,z,w; };
struct {
    int slot=-1;
    void fail(const char *s,int,int) {throw std::string(s);}
} progress;
#define CHECK(expr) (void)(expr)
#define hipMemcpy(d,s,n,kind) std::memcpy(d,s,n)
#include <vector>
using uint4 = Marker;
int main() {
    struct { int ring=3; } p;
    bool guarded=true;
    Marker flags[3]{};
    std::vector<Marker> markers(p.ring);
""" + reader + r"""
    check_guard();
    flags[1]={~0u,~0u,~0u,~0u};
    for (int i=0;i<2;++i) {
        try { check_guard(); return 1; }
        catch (std::string &s) {
            assert(s=="b128_guard_v1 rejected address" && progress.slot==1);
        }
    }
    flags[2].x=1;
    try { check_guard(); return 2; }
    catch (std::string &s) {
        assert(s=="corrupt rejection marker" && progress.slot==2);
    }
}
"""
    exe = tmp_path/"sticky"
    subprocess.run(["c++","-std=c++17","-x","c++","-","-o",exe],
                   input=program, text=True, check=True)
    subprocess.run([exe], check=True)
