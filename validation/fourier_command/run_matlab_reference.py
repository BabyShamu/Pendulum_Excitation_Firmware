"""Run the unchanged, hash-verified model chart on offline fixtures."""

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
CHART_HASH = "787ff172fabe5d43eba1851631d77cc56c4cadd9ce8a2533fb083c2b14cd16c3"
MATLAB = Path(os.environ.get("MATLAB_EXE", r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe"))
ARCHIVE = (ROOT.parent.parent / "Thesis" / "03_MATLAB" / "Validation" / "Results"
           / "PracticalFourierSimscape_20261212_224026_219")


def main() -> None:
    if not MATLAB.is_file():
        raise RuntimeError(f"Existing MATLAB executable not found: {MATLAB}")
    with zipfile.ZipFile(MODEL) as archive:
        root = ET.fromstring(archive.read("simulink/stateflow/chart_101.xml"))
    scripts = [node for node in root.iter("P") if node.get("Name") == "script"]
    if len(scripts) != 1:
        raise RuntimeError(f"Expected one waveform script, found {len(scripts)}")
    source = "".join(scripts[0].itertext())
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if digest != CHART_HASH:
        raise RuntimeError(f"Waveform chart hash mismatch: {digest}")
    prior = ROOT / "validation" / "excitation_scaling" / "matlab_reference.csv"
    if hashlib.sha256(prior.read_bytes()).hexdigest() != (
        "c1e8c0e75a354187e1a7690f1d5d048eaabec1c385d2322035898cf2c82d8ed9"
    ):
        raise RuntimeError("Stage 4 MATLAB fixture hash mismatch")
    manifest = ROOT / "validation" / "actuator_compensation" / "matlab_reference_sources.csv"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != (
        "299afbc837d09b36d5f969d69bad3c66fd654d6cbd621211a7a0eefff842e225"
    ):
        raise RuntimeError("Archived sample manifest hash mismatch")
    if hashlib.sha256((ARCHIVE / "run_info.json").read_bytes()).hexdigest() != (
        "a5b1772b4063a1e058ebb255073dcf6bd19c4e98697f73aa9232153d77ec4afa"
    ):
        raise RuntimeError("Archived simulation metadata hash mismatch")
    with manifest.open(newline="", encoding="utf-8") as stream:
        sources = list(csv.DictReader(stream))
    if len(sources) != 16:
        raise RuntimeError("Expected 16 archived simulation recordings")
    if {path.name for path in ARCHIVE.glob("*_samples.csv")} != {
        row["filename"] for row in sources
    }:
        raise RuntimeError("Archived simulation file set mismatch")
    for row in sources:
        filename = ARCHIVE / row["filename"]
        if hashlib.sha256(filename.read_bytes()).hexdigest() != row["sha256"]:
            raise RuntimeError(f"Archived recording hash mismatch: {filename}")
    with tempfile.TemporaryDirectory(prefix="fourier-command-matlab-") as directory:
        temp = Path(directory)
        (temp / "Fourier_Command_Generator.m").write_bytes(source.encode("utf-8"))
        preferences = temp / "preferences"
        preferences.mkdir()
        env = os.environ.copy()
        env["MATLAB_PREFDIR"] = str(preferences)
        env["FOURIER_COMMAND_CHART_DIR"] = str(temp)
        subprocess.run(
            [str(MATLAB), "-batch",
             "run('validation\\fourier_command\\generate_matlab_reference.m')"],
            cwd=ROOT, env=env, check=True,
        )
    print(f"Verified authoritative waveform chart SHA-256: {digest}")


if __name__ == "__main__":
    main()
