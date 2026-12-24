"""Extract the audited chart read-only and run the offline MATLAB fixture generator."""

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
CHART_HASH = "64229bf61d282aae6307f46aab02599abaf988d81610d9c0dcc7d2e23c7c0e26"
MATLAB = Path(os.environ.get("MATLAB_EXE", r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe"))
HERE = Path(__file__).resolve().parent
ARCHIVE = (ROOT.parent.parent / "Thesis" / "03_MATLAB" / "Validation" / "Results"
           / "PracticalFourierSimscape_20261212_224026_219")


def main() -> None:
    if not MATLAB.is_file():
        raise RuntimeError(f"Existing MATLAB executable not found: {MATLAB}")
    with zipfile.ZipFile(MODEL) as archive:
        chart = ET.fromstring(archive.read("simulink/stateflow/chart_83.xml"))
    scripts = [node for node in chart.iter("P") if node.get("Name") == "script"]
    if len(scripts) != 1:
        raise RuntimeError(f"Expected one compensation chart script, found {len(scripts)}")
    source = "".join(scripts[0].itertext()).encode("utf-8")
    digest = hashlib.sha256(source).hexdigest()
    if digest != CHART_HASH:
        raise RuntimeError(f"Compensation chart hash mismatch: {digest}")
    with tempfile.TemporaryDirectory(prefix="actuator-compensation-matlab-") as directory:
        temp = Path(directory)
        chart_dir = temp / "chart"
        chart_dir.mkdir()
        (chart_dir / "Actuator_Compensation_and_Excitation_Scaling.m").write_bytes(source)
        preferences = temp / "preferences"
        preferences.mkdir()
        env = os.environ.copy()
        env["MATLAB_PREFDIR"] = str(preferences)
        env["ACTUATOR_COMPENSATION_CHART_DIR"] = str(chart_dir)
        subprocess.run(
            [str(MATLAB), "-batch", "run('validation\\actuator_compensation\\generate_matlab_reference.m')"],
            cwd=ROOT, env=env, check=True,
        )
    manifest = HERE / "matlab_reference_sources.csv"
    with manifest.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        filename = row["filename"]
        if Path(filename).name != filename:
            raise RuntimeError(f"Unexpected archived source filename: {filename}")
        row["sha256"] = hashlib.sha256((ARCHIVE / filename).read_bytes()).hexdigest()
    with manifest.open("w", newline="", encoding="ascii") as stream:
        writer = csv.DictWriter(stream, fieldnames=["origin", "filename", "sha256"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Verified authoritative compensation chart SHA-256: {digest}")


if __name__ == "__main__":
    main()
