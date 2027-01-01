"""Read the reviewed shader-clock calibration without the capture tools."""
import hashlib
import json
from pathlib import Path

from . import paths


def shader_parameters():
    f = Path(paths.BUNDLED) / "clock_model_v1.json"
    data = f.read_bytes()
    if hashlib.sha256(data).hexdigest() != "5c5660b99110b56ed4216dcc83b14903f4c75f6e7ae2adc61dce4c38a25ce5bb":
        raise ValueError("wrong shader calibration")
    return json.loads(data)
