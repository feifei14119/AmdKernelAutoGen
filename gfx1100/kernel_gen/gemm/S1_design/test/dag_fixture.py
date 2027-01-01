from gemm_pipeline import analyze_resources, lower_pipeline
from scheduler.graph import Graph, Structure
from scheduler.verifier import verify


def program(p, t, hw):
    graph = Graph(p, t, Structure("AB", 2, 1))
    ir = lower_pipeline(p, t, t.vgpr_buffers, graph=graph, order=graph.reference())
    analyze_resources(ir, hw)
    verify(ir)
    return ir
