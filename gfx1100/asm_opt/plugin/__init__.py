import importlib.util
from pathlib import Path

from ..core import API, Edge, Group, digest, require, sha


class Generic:
    name = "generic"
    api_version = API

    def groups(self, p):
        return [Group(str(x.id), (x.id,)) for x in p.code]

    def constraints(self, p):
        return []

    def mapping(self, p):
        return {x.id: x.stack for x in p.code}


def load(spec):
    if spec == "generic":
        return Generic(), sha(__file__)
    path = Path(spec).resolve()
    if path.is_dir():
        path /= "plugin.py"
    module = importlib.util.spec_from_file_location("asmopt_client", path)
    m = importlib.util.module_from_spec(module)
    module.loader.exec_module(m)
    obj = m.Plugin()
    require(obj.api_version == API and obj.name, "plugin API mismatch")
    fingerprint = {str(path): sha(path)}
    for item in getattr(obj, "resources", ()):
        resource = (path.parent / item).resolve()
        fingerprint[str(resource)] = sha(resource)
    return obj, digest(fingerprint)


def contract(plugin, p):
    groups = plugin.groups(p)
    require(len({g.name for g in groups}) == len(groups), "duplicate group name")
    require(
        all(isinstance(g, Group) and g.ids for g in groups)
        and [i for g in groups for i in g.ids] == list(range(len(p.code))),
        "invalid group coverage",
    )
    extra = plugin.constraints(p)
    require(all(isinstance(e, Edge) for e in extra), "invalid constraint")
    return groups, extra
