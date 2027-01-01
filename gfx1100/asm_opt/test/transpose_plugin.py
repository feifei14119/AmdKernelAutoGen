"""An independently loaded, non-matrix operation plugin."""

from asm_opt.core import Edge, Group, require


class Plugin:
    api_version = 1
    name = "transpose"

    def identify(self, program, context):
        require("lds_transpose" in program.labels and not any(context.values()), "wrong fixture")

    def groups(self, program):
        self.identify(program, {})
        result = []
        i = 0
        while i < len(program.code):
            x = program.code[i]
            if x.op == "v_and_b32":
                result.extend(
                    (Group("row_column", (i, i + 1)), Group("offset", (i + 2, i + 3, i + 4)))
                )
                i += 5
            else:
                result.append(Group("i" + str(i), (i,)))
                i += 1
        return result

    def constraints(self, program):
        a, b = [x.id for x in program.code if x.memory.startswith("ds:")]
        return [Edge(a, b, "Lifetime", "all lanes publish before transpose read", origin=self.name)]

    def mapping(self, program):
        return {i: g.name for g in self.groups(program) for i in g.ids}

    def strategies(self, program, level):
        if level == "L2":
            a, b = next(g.ids for g in self.groups(program) if g.name == "row_column")
            yield "transpose.coordinates", [{"op": "swap", "source": a, "target": b}]

    def diagnostics(self, trace, mapping):
        return {"waves": trace["complete"], "groups": sorted(set(mapping.values()))}
