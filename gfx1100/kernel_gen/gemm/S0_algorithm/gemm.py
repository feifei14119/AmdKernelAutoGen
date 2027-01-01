"""GEMM 的数学语义和分块演示。输入是已表示的数值，Python 不模拟硬件舍入。"""


def shape(matrix):
    if not matrix or not matrix[0] or any(len(row) != len(matrix[0]) for row in matrix):
        raise ValueError("矩阵必须非空且等宽")
    return len(matrix), len(matrix[0])


def dimensions(a, b):
    m, k = shape(a)
    inner, n = shape(b)
    if k != inner:
        raise ValueError("A 的列数必须等于 B 的行数")
    return m, n, k


def reference(a, b):
    """从一个输出元素开始。每个 (i,j) 都有自己的累加器。"""
    m, n, k = dimensions(a, b)
    c = [[0] * n for _ in range(m)]
    for i in range(m):
        for j in range(n):
            acc = 0
            for t in range(k):
                acc += a[i][t] * b[t][j]
            c[i][j] = acc
    return c


def spans(size, width):
    """半开区间。最后一个块可能更短。"""
    if type(width) is not int or width < 1:
        raise ValueError("分块宽度必须是正整数")
    for start in range(0, size, width):
        yield start, min(start + width, size)


def blocked(a, b, tile, observe=None):
    """保持每个输出的归约顺序。不同输出块可独立执行。"""
    m, n, k = dimensions(a, b)
    bm, bn, bk = tile
    c = [[0] * n for _ in range(m)]
    for i0, i1 in spans(m, bm):
        for j0, j1 in spans(n, bn):
            previous = None
            for t0, t1 in spans(k, bk):
                for t in range(t0, t1):
                    for i in range(i0, i1):
                        for j in range(j0, j1):
                            c[i][j] += a[i][t] * b[t][j]
                if observe is not None:
                    step = f"sum({i0},{j0},{t1})"
                    observe(dict(id=step, previous=previous,
                                 A=[i0, i1, t0, t1], B=[t0, t1, j0, j1],
                                 C=[i0, i1, j0, j1], final=t1 == k,
                                 partial=[row[j0:j1] for row in c[i0:i1]]))
                    previous = step
    return c


# 以下描述供 Design 读取。这里没有设备、指令或存储层级选择。
ACCUMULATOR = {"fp16": "fp32", "bf16": "fp32", "fp32": "fp32", "int8": "int32"}
ELEMENT_BYTES = {"fp16": 2, "bf16": 2, "fp32": 4, "int8": 1, "int32": 4}
INDICES = {"A": "it", "B": "tj", "C": "ij"}
OPS_PER_UPDATE = 2
EQUATION = "C[i,j] = sum(A[i,t] * B[t,j] for t in range(K))"


def semantics(dtype):
    if dtype not in ACCUMULATOR:
        raise ValueError(f"未知 GEMM 输入类型 {dtype}")
    return dict(schema="gemm-algorithm/1", equation=EQUATION, axes=dict(i="M", j="N", t="K"),
                indices=dict(INDICES), independent=["i", "j"], reduction="t",
                input=dtype, accumulator=ACCUMULATOR[dtype], output=ACCUMULATOR[dtype],
                initial=0, update=["A[i,t]", "B[t,j]", "acc[i,j,t]"],
                produces="acc[i,j,t+1]", store="C[i,j] <- acc[i,j,K]",
                reuse_along={"A": "j", "B": "i"}, ops_per_update=OPS_PER_UPDATE)


def leading_dimensions(m, n, k, layout, padding):
    if (len(layout) != 3 or any(x not in "rc" for x in layout) or len(padding) != 3
            or any(type(x) is not int or x < 0 for x in padding)):
        raise ValueError("A/B/C 各需要一个 r/c 布局和非负 padding")
    size = dict(i=m, j=n, t=k)
    return tuple(size[axes[1 if order == "r" else 0]] + pad
                 for axes, order, pad in zip(INDICES.values(), layout, padding))


def useful_ops(m, n, k):
    return OPS_PER_UPDATE * m * n * k


def logical_bytes(m, n, k, dtype):
    return (m*k + k*n)*ELEMENT_BYTES[dtype] + m*n*ELEMENT_BYTES[ACCUMULATOR[dtype]]


def example(tile=(2, 2, 2)):
    # 非方阵，K 与 N 均有尾块，正负数和零便于手算。
    a = [[1, 2, 3], [-1, 0, 2]]
    b = [[2, 1, 0], [1, 0, 2], [0, -1, 1]]
    steps = []
    c = blocked(a, b, tile, steps.append)
    if c != reference(a, b) or c != [[4, -2, 7], [-2, -3, 2]]:
        raise ValueError("GEMM 分块演示与手算或逐元素结果不一致")
    return dict(A=a, B=b, tile=list(tile), steps=steps, C=c)
