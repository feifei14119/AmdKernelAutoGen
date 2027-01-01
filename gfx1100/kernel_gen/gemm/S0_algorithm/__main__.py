"""运行小矩阵示例，打印可手算的累加过程或 JSON。"""
import argparse
import json
from .gemm import ACCUMULATOR, dimensions, example, leading_dimensions, semantics, useful_ops


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tile", nargs=3, type=int, default=(2, 2, 2), metavar=("M","N","K"))
    p.add_argument("--layout", default="rcr")
    p.add_argument("--pad", type=int, nargs=3, default=(0, 0, 0))
    p.add_argument("--dtype", choices=ACCUMULATOR, default="fp16")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        data = example(args.tile)
        m, n, k = dimensions(data["A"], data["B"])
        ld = leading_dimensions(m, n, k, args.layout, args.pad)
    except ValueError as exc:
        p.error(str(exc))
    spec = semantics(args.dtype)
    data.update(algorithm=spec, layout=args.layout, ld=ld, useful_ops=useful_ops(m,n,k))
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(spec["equation"])
    print(f"M={m} N={n} K={k}   {args.dtype} → {spec['output']}   {args.layout}   LD={ld}")
    for name in "AB":
        print(f"{name} = {data[name]}")
    print("C[0,0] = 1×2 + 2×1 + 3×0 = 4")
    print("每次读取 A 和 B 的子矩阵，更新 C 的部分和。切片右端不包含在内。")
    for step in data["steps"]:
        def region(name):
            i,j,t,u = step[name]
            return f"{name}[{i}:{j},{t}:{u}]"
        end = "写回" if step["final"] else "保留"
        print(f"{step['id']} ← {step['previous'] or '0'} + {region('A')} @ {region('B')}"
              f"   {end} {region('C')} = {step['partial']}")
    print(f"C = {data['C']}   与逐元素和手算结果一致。")
    print("同一 A 块可服务多个输出列，同一 B 块可服务多个输出行。")


if __name__ == "__main__":
    main()
