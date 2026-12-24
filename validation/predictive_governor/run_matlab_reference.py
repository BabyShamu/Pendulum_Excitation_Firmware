"""Extract the verified governor chart and generate disconnected fixtures."""

from __future__ import annotations

import csv
import hashlib
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODEL = (ROOT.parent.parent / "Thesis" / "04_Simscape" / "Models"
         / "Pendulum_Release_Mechanism_Simscape_Model.slx")
ARCHIVE = (ROOT.parent.parent / "Thesis" / "03_MATLAB" / "Validation" / "Results"
           / "PracticalFourierSimscape_20261212_224026_219")
CHART_HASH = "4e0b19b81e734ce5bba702af3cf3848da6d36ab5af8e01b2461c28a546cab6f5"
MATLAB = Path(os.environ.get("MATLAB_EXE", r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe"))


def main() -> None:
    if not MATLAB.is_file():
        raise RuntimeError(f"Existing MATLAB executable not found: {MATLAB}")
    manifest = ROOT / "validation" / "actuator_compensation" / "matlab_reference_sources.csv"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != (
        "299afbc837d09b36d5f969d69bad3c66fd654d6cbd621211a7a0eefff842e225"
    ):
        raise RuntimeError("Archived simulation manifest hash mismatch")
    with manifest.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        path = ARCHIVE / row["filename"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise RuntimeError(f"Archived sample hash mismatch: {path}")
    if len(rows) != 16:
        raise RuntimeError("Expected 16 archived simulation recordings")
    with zipfile.ZipFile(MODEL) as archive:
        chart = ET.fromstring(archive.read("simulink/stateflow/chart_118.xml"))
    scripts = [p for p in chart.iter("P") if p.get("Name") == "script"]
    if len(scripts) != 1:
        raise RuntimeError("Expected one governor chart script")
    source = "".join(scripts[0].itertext())
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if digest != CHART_HASH:
        raise RuntimeError(f"Governor chart hash mismatch: {digest}")
    signature = "function [cmd,lambda,pz,pv,pa,fallback] = ..."
    initialized = "    prev = 0;\nend\n\n%% 3."
    disabled = "    prev = 0;\n\n    return;"
    updated = "prev = c;\n\n%% 10."
    if any(source.count(s) != 1 for s in (signature, initialized, disabled, updated)):
        raise RuntimeError("Cannot instrument governor state unambiguously")
    instrumented = source.replace(
        signature, "function [cmd,lambda,pz,pv,pa,fallback,stateX,statePrev] = ...", 1
    ).replace(initialized, "    prev = 0;\nend\nstateX = x; statePrev = prev;\n\n%% 3.", 1
    ).replace(disabled, "    prev = 0;\n    stateX = x; statePrev = prev;\n\n    return;", 1
    ).replace(updated, "prev = c;\nstateX = x; statePrev = prev;\n\n%% 10.", 1)
    with tempfile.TemporaryDirectory(prefix="predictive-governor-matlab-") as directory:
        temp = Path(directory)
        original = source.replace("Predictive_Constraint_Governor(", "Reference_Governor(", 1)
        diagnostic = instrumented.replace("Predictive_Constraint_Governor(", "Diagnostic_Governor(", 1)
        quantized = instrumented.replace("Predictive_Constraint_Governor(", "Quantized_Governor(", 1)
        for name, text in (("Reference_Governor", original), ("Diagnostic_Governor", diagnostic),
                           ("Quantized_Governor", quantized)):
            (temp / f"{name}.m").write_bytes(text.encode("utf-8"))
        pref = temp / "preferences"
        pref.mkdir()
        env = os.environ.copy()
        env["MATLAB_PREFDIR"] = str(pref)
        env["PREDICTIVE_GOVERNOR_CHART_DIR"] = str(temp)
        subprocess.run(
            [str(MATLAB), "-batch",
             "run('validation\\predictive_governor\\generate_matlab_reference.m')"],
            cwd=ROOT, env=env, check=True,
        )
    print(f"Verified authoritative governor chart SHA-256: {digest}")


if __name__ == "__main__":
    main()
