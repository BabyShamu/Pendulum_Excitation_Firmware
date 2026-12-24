"""Extract hash-verified reference charts and generate offline comparisons."""
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
THESIS = ROOT.parent.parent / "Thesis"
MODEL = THESIS / "04_Simscape" / "Models" / "Pendulum_Release_Mechanism_Simscape_Model.slx"
MATLAB = Path(os.environ.get("MATLAB_EXE", r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe"))
CHARTS = (
    ("simulink/stateflow/chart_164.xml", "Amplitude_Regulator",
     "2d6758a0ccd4ba30ebcec5a3b4063bf928fbf4c2950be0e552808a80c9a2a395"),
    ("simulink/stateflow/chart_140.xml", "Low_Amplitude_Protection",
     "b938d1d745ca39e3924ec4753e24e06ba27d2227a5c2c64698263f4b690fc85c"),
)
ARCHIVES = {
    "AmplitudeRegulation_P_20261223_124450_228": "ec3008bcc412d78228480562d5d0df179634bd6a98b0c30a45796e26d721cd37",
    "AmplitudeRegulation_PI_20261223_125633_620": "e9727100355ce7d5d17c028986a6ddb9323590b29fef20879d2a88be4c4440c9",
}


def main() -> None:
    if not MATLAB.is_file():
        raise RuntimeError(f"MATLAB not found: {MATLAB}")
    for folder, expected in ARCHIVES.items():
        path = THESIS / "03_MATLAB" / "Validation" / "Results" / folder / "Trace.mat"
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"Archived trajectory hash mismatch: {path}: {actual}")
    with tempfile.TemporaryDirectory(prefix="amplitude-reference-") as directory:
        temp = Path(directory)
        with zipfile.ZipFile(MODEL) as archive:
            for member, name, expected in CHARTS:
                root = ET.fromstring(archive.read(member))
                scripts = [p for p in root.iter("P") if p.get("Name") == "script"]
                if len(scripts) != 1:
                    raise RuntimeError(f"Expected exactly one script: {member}")
                source = "".join(scripts[0].itertext())
                actual = hashlib.sha256(source.encode()).hexdigest()
                if actual != expected:
                    raise RuntimeError(f"Chart hash mismatch: {member}: {actual}")
                (temp / f"{name}.m").write_text(source, encoding="utf-8")
                if name == "Amplitude_Regulator":
                    replacements = (
                        ("[error_rad, rhoRequested, rho]", "[error_rad, rhoRequested, rho, iState, pRho]"),
                        ("previousRho   = 0.0;\n\nend", "previousRho   = 0.0;\n\nend\niState = integralState; pRho = previousRho;"),
                        ("previousRho   = 1.0;", "previousRho   = 1.0;\n    iState = integralState; pRho = previousRho;"),
                        ("previousRho   = 0.0;\n\n    return;", "previousRho   = 0.0;\n    iState = integralState; pRho = previousRho;\n\n    return;"),
                        ("previousRho = rho;", "previousRho = rho;\niState = integralState; pRho = previousRho;"),
                    )
                else:
                    replacements = (
                        ("[stopLow, lowTime_s]", "[stopLow, lowTime_s, nLow, isTripped]"),
                        ("tripped = false;\nend", "tripped = false;\nend\nnLow = lowSamples; isTripped = tripped;"),
                        ("tripped = false;\n\n    return;", "tripped = false;\n    nLow = lowSamples; isTripped = tripped;\n\n    return;"),
                        ("lowTime_s = max(0.0, (lowSamples - 1.0) * Ts);\n\n    return;", "lowTime_s = max(0.0, (lowSamples - 1.0) * Ts);\n    nLow = lowSamples; isTripped = tripped;\n\n    return;"),
                        ("stopLow = tripped;", "stopLow = tripped;\nnLow = lowSamples; isTripped = tripped;"),
                    )
                instrumented = source
                for old, new in replacements:
                    if instrumented.count(old) != 1:
                        raise RuntimeError(f"Ambiguous instrumentation in {name}: {old}")
                    instrumented = instrumented.replace(old, new, 1)
                instrumented = instrumented.replace(name + "(", "Diagnostic_" + name + "(", 1)
                (temp / f"Diagnostic_{name}.m").write_text(instrumented, encoding="utf-8")
        pref = temp / "preferences"
        pref.mkdir()
        env = os.environ.copy()
        env["MATLAB_PREFDIR"] = str(pref)
        env["AMPLITUDE_CHART_DIR"] = str(temp)
        subprocess.run(
            [str(MATLAB), "-batch", "run('validation\\amplitude_regulator\\generate_matlab_reference.m')"],
            cwd=ROOT, env=env, check=True,
        )


if __name__ == "__main__":
    main()
