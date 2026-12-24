"""Extract and execute the hash-verified Simscape chart without modifying it."""

from __future__ import annotations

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
CHART_HASH = "64229bf61d282aae6307f46aab02599abaf988d81610d9c0dcc7d2e23c7c0e26"
MATLAB = Path(os.environ.get("MATLAB_EXE", r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe"))


def main() -> None:
    if not MATLAB.is_file():
        raise RuntimeError(f"Existing MATLAB executable not found: {MATLAB}")
    with zipfile.ZipFile(MODEL) as archive:
        chart = ET.fromstring(archive.read("simulink/stateflow/chart_83.xml"))
    scripts = [node for node in chart.iter("P") if node.get("Name") == "script"]
    if len(scripts) != 1:
        raise RuntimeError(f"Expected one chart script, found {len(scripts)}")
    source = "".join(scripts[0].itertext())
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if digest != CHART_HASH:
        raise RuntimeError(f"Reference chart hash mismatch: {digest}")
    signature = "function [U,gain] = Actuator_Compensation_and_Excitation_Scaling("
    initialization = "gain = 0;"
    if source.count(signature) != 1 or source.count(initialization) != 1:
        raise RuntimeError("Reference chart cannot be instrumented unambiguously")
    instrumented = source.replace(
        signature, "function [U,gain,b,lim] = Scaling_Instrumented(", 1
    ).replace(initialization, initialization + "\nb = zeros(1,4);\nlim = zeros(1,4);", 1)
    with tempfile.TemporaryDirectory(prefix="excitation-scaling-matlab-") as directory:
        temp = Path(directory)
        chart_dir = temp / "chart"
        chart_dir.mkdir()
        (chart_dir / "Actuator_Compensation_and_Excitation_Scaling.m").write_bytes(
            source.encode("utf-8")
        )
        (chart_dir / "Scaling_Instrumented.m").write_bytes(instrumented.encode("utf-8"))
        preferences = temp / "preferences"
        preferences.mkdir()
        env = os.environ.copy()
        env["MATLAB_PREFDIR"] = str(preferences)
        env["EXCITATION_SCALING_CHART_DIR"] = str(chart_dir)
        subprocess.run(
            [str(MATLAB), "-batch", "run('validation\\excitation_scaling\\generate_matlab_reference.m')"],
            cwd=ROOT, env=env, check=True,
        )
    print(f"Verified authoritative chart SHA-256: {digest}")


if __name__ == "__main__":
    main()
