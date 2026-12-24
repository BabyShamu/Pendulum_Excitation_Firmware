"""Generate isolated binary64 experiments from hash-verified binary32 modules."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INPUTS = {
    "actuator_compensation": {
        "c": "a9214b9b7d200641b9c0efbd3957de313426688498cc8f8a26aabb4b27eb0f6a",
        "h": "9a309a05243a7d64ac92a0069b19f01c7f1e940d71e60abaddf016ad27f561c0",
    },
    "excitation_scaling": {
        "c": "9503f7933db828acd472caa284cfe1e8a05ed6a817a7fed5cc3f9102593edd00",
        "h": "6ae438a48b652dce2af46dd392a9d3150c4b4489b7a5dd2988f942c9aad61bc0",
    },
    "fourier_command": {
        "c": "248b5dd95fb773cd009db0e0696249e8f344d9e5754d69cb7af32f774714695f",
        "h": "1eee9309aea2bc793ab6f854e739913824f0fb9a2bed6702406117f96ca161d0",
    },
}


def generate(destination: Path) -> list[Path]:
    if not destination.is_dir() or any(destination.iterdir()):
        raise ValueError("Destination must be an existing empty directory")
    generated = []
    for module, extensions in INPUTS.items():
        for extension, expected in extensions.items():
            path = ROOT / "lib" / module / "src" / f"{module}.{extension}"
            source = path.read_bytes()
            if hashlib.sha256(source).hexdigest() != expected:
                raise RuntimeError(f"Unexpected validated source hash: {path}")
            text = source.decode("utf-8")
            text = text.replace("FLT_MANT_DIG != 24", "DBL_MANT_DIG != 53")
            text = text.replace("FLT_MAX_EXP != 128", "DBL_MAX_EXP != 1024")
            text = re.sub(r"\bfloat\b", "double", text)
            text = text.replace("#include <double.h>", "#include <float.h>")
            text = text.replace("sizeof(double) == 4U", "sizeof(double) == 8U")
            text = re.sub(r"(?<=[0-9.])f\b", "", text)
            text = re.sub(r"\b(sin|cos|hypot|fabs|fmin|fmax)f\b", r"\1", text)
            output = destination / path.name
            output.write_text(text, encoding="utf-8", newline="\n")
            generated.append(output)
    return generated
