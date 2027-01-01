import pytest
from boundary import check


@pytest.mark.parametrize("statement", [
    "if False: import kernel_gen",
    "from gfx1100 import mlop",
    "try:\n import gemm\nexcept ImportError: pass",
    "from importlib import import_module as load\nload('gfx1100.kernel_gen.backend')",
    "__import__(name='asm_opt_plugin')",
    "import importlib\nimportlib.import_module('kernel_gen.' + name)",
    "import importlib\nimportlib.import_module(package_name)",
    "path = '../mlop/gemm/'",
])
def test_hidden_dependencies(tmp_path, statement):
    (tmp_path / "module.py").write_text(statement)
    with pytest.raises(SystemExit):
        check(tmp_path)


def test_public_registry(tmp_path):
    (tmp_path / "module.py").write_text(
        "from importlib import import_module\nimport_module('asm_opt.actions.' + name)")
    check(tmp_path)
