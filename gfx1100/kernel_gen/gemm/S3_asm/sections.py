"""Place inline definitions by role, independently of their dynamic call order."""


def banner(title, detail):
    rule = "// " + "=" * 70
    return f"\n{rule}\n// {title}\n{rule}\n// {detail}"


class Sections:
    def __init__(self):
        self.address = []
        self.data = []
        self.compute = []
        self.control = []

    def render(self):
        return [
            banner("地址计算函数", "Global and LDS byte offsets from TG origins and lane indices. LD in elements."),
            *self.address,
            banner("数据读写", "Issue transfers using byte displacements. The caller owns completion waits."),
            *self.data,
            banner("计算函数", "Each K16 consumes A and B fragments and updates FP32 accumulators in place."),
            *self.compute,
            banner("循环控制函数", "Fill, rotate and drain. A barrier publishes LDS writes before consumption."),
            *self.control,
            banner("主函数", "Kernarg pointer and workgroup ID → indexed tile → C. Inline calls share registers."),
        ]


def define(section, signature, *ops, note=None):
    section.append("")
    if note:
        section.append(f"// {note}")
    section.extend([f".macro {signature}",
                    *[op if op.endswith(":") else "    " + op for op in ops],
                    ".endm"])
    return signature.split()[0]
