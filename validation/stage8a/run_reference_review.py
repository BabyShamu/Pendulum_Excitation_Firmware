"""Run isolated chart checks without loading or modifying the Simscape model."""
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
MATLAB = Path(os.environ.get("MATLAB_EXE", r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe"))
CHARTS = {
    "regulator": ("simulink/stateflow/chart_164.xml", "Amplitude_Regulator",
                  "2d6758a0ccd4ba30ebcec5a3b4063bf928fbf4c2950be0e552808a80c9a2a395"),
    "protection": ("simulink/stateflow/chart_140.xml", "Low_Amplitude_Protection",
                   "b938d1d745ca39e3924ec4753e24e06ba27d2227a5c2c64698263f4b690fc85c"),
    "waveform": ("simulink/stateflow/chart_101.xml", "Fourier_Command_Generator",
                 "787ff172fabe5d43eba1851631d77cc56c4cadd9ce8a2533fb083c2b14cd16c3"),
    "governor": ("simulink/stateflow/chart_118.xml", "Predictive_Constraint_Governor",
                 "4e0b19b81e734ce5bba702af3cf3848da6d36ab5af8e01b2461c28a546cab6f5"),
}


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise RuntimeError(f"Cannot instrument chart unambiguously: {old!r}")
    return text.replace(old, new, 1)


def main() -> None:
    if not MATLAB.is_file():
        raise RuntimeError(f"MATLAB executable not found: {MATLAB}")
    with tempfile.TemporaryDirectory(prefix="stage8a-reference-") as directory:
        temp = Path(directory)
        with zipfile.ZipFile(MODEL) as archive:
            for kind, (member, name, expected) in CHARTS.items():
                root = ET.fromstring(archive.read(member))
                scripts = [p for p in root.iter("P") if p.get("Name") == "script"]
                if len(scripts) != 1:
                    raise RuntimeError(f"Expected one chart script: {member}")
                source = "".join(scripts[0].itertext())
                actual = hashlib.sha256(source.encode()).hexdigest()
                if actual != expected:
                    raise RuntimeError(f"Chart hash mismatch: {member}: {actual}")
                if kind == "regulator":
                    names = ("RegDeg", "RegRad", "RegFresh", "RegInvalid", "RegBypass")
                    diagnostic = replace_once(source, "[error_rad, rhoRequested, rho]",
                                              "[error_rad, rhoRequested, rho, iState, pRho]")
                    for old, new in (
                        ("previousRho   = 0.0;\n\nend", "previousRho   = 0.0;\n\nend\niState = integralState; pRho = previousRho;"),
                        ("previousRho   = 1.0;", "previousRho   = 1.0;\n    iState = integralState; pRho = previousRho;"),
                        ("previousRho   = 0.0;\n\n    return;", "previousRho   = 0.0;\n    iState = integralState; pRho = previousRho;\n\n    return;"),
                        ("previousRho = rho;", "previousRho = rho;\niState = integralState; pRho = previousRho;"),
                    ):
                        diagnostic = replace_once(diagnostic, old, new)
                    original = replace_once(source, name + "(", "RegOriginal(")
                    (temp / "RegOriginal.m").write_text(original, encoding="utf-8")
                elif kind == "governor":
                    names = ("GovAdvance", "GovFreeze")
                    diagnostic = replace_once(source,
                        "function [cmd,lambda,pz,pv,pa,fallback] = ...",
                        "function [cmd,lambda,pz,pv,pa,fallback,stateX,statePrev] = ...")
                    for old, new in (
                        ("    prev = 0;\nend\n\n%% 3.", "    prev = 0;\nend\nstateX = x; statePrev = prev;\n\n%% 3."),
                        ("    prev = 0;\n\n    return;", "    prev = 0;\n    stateX = x; statePrev = prev;\n\n    return;"),
                        ("prev = c;\n\n%% 10.", "prev = c;\nstateX = x; statePrev = prev;\n\n%% 10."),
                    ):
                        diagnostic = replace_once(diagnostic, old, new)
                else:
                    names = ("LowReference",) if kind == "protection" else ("WaveReference",)
                    diagnostic = source
                for alias in names:
                    copy = replace_once(diagnostic, name + "(", alias + "(")
                    (temp / f"{alias}.m").write_text(copy, encoding="utf-8")
        pref = temp / "preferences"
        pref.mkdir()
        env = os.environ.copy()
        env["MATLAB_PREFDIR"] = str(pref)
        env["STAGE8A_CHART_DIR"] = str(temp)
        subprocess.run(
            [str(MATLAB), "-batch", "run('validation\\stage8a\\reference_review.m')"],
            cwd=ROOT, env=env, check=True,
        )


if __name__ == "__main__":
    main()
