"""Prepare a disposable synthetic repository. No hosts or credentials are read."""
import json
from pathlib import Path
import subprocess
import sys

base = Path(sys.argv[1]).resolve()
root = base / "fixture"
root.mkdir(parents=True)
(root / "ranges.py").write_text('''def span(values):
    """Return max minus min of a nonempty sequence of numbers."""
    return max(values) + min(values)
''')
(root / "test_ranges.py").write_text('''from ranges import span
for values in ([4, 7], [-7, -4], [-2, 8], [1], [2.5, 0.5]):
    assert span(values) == max(values) - min(values), values
''')
for argv in (["init","-q"], ["add","."], ["-c","user.name=Fixture","-c","user.email=demo@example.invalid",
                                         "commit","-qm","Synthetic range calculation"]):
    subprocess.run(["git","-c","core.hooksPath=/dev/null",*argv], cwd=root,check=True)
scope = dict(files=["ranges.py","test_ranges.py"], writable=["ranges.py"],
             tests={"unit":["python3","-B","test_ranges.py"]},
             experiments={"sample":["python3","-B","-c","from ranges import span; print(span([8,11]))"]})
config = dict(workspace=str(root),providers={"amd":dict(protocol="chat",model="gpt-4.1",
              base_url="https://llm-api.amd.com/Unified/v1", stream=False, max_tokens=1024,retries=2)},
              roles={mode:dict(**scope,provider="amd",mode=mode) for mode in ("edit","review")})
job = dict(id="span-demo",objective="Implement the documented numeric range for arbitrary nonempty sequences.",
           steps=[dict(id="change",role="edit",prompt="Read both files, reproduce the failure with unit, fix the function, run unit and sample, inspect diff."),
                  dict(id="audit",role="review",depends=["change"],prompt="Independently check the patch and tests. Run unit. Reject overfitting.")],
           budget=dict(seconds=600,max_attempts=3,max_tokens=48000))
for name,data in (("roles",config),("job",job)):
    (base / (name+".json")).write_text(json.dumps(data,indent=2))
