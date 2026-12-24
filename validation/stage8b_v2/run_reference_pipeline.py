"""Run hash-verified Simscape chart copies as a disconnected replay."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
THESIS = ROOT.parent.parent / "Thesis"
MODEL = THESIS / "04_Simscape" / "Models" / "Pendulum_Release_Mechanism_Simscape_Model.slx"
LOOKUP = (THESIS / "03_MATLAB" / "Validation" / "Results"
          / "PracticalFourierScheduler_20261212_212034_649" / "lookup_tables.mat")
MATLAB = Path(os.environ.get("MATLAB_EXE", r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe"))
EXPECTED_MODEL = "060349828f935c95bc702c256f024844337c8ec2aae47c86fc35c6d922dde0ce"
EXPECTED_LOOKUP = "f961b9df2cb4d6f87ca38483d93281e93be4654bdde513ae677d5927c5718d1e"
CHARTS = {
    152: ("Adaptive_PLL", "RefPLL", "ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666"),
    40: ("Fourier_Coefficient_Scheduler", "RefScheduler", "8d874966217153fe98eb444d7257fcb019e38a739f489d3497c1bf4efefd3564"),
    83: ("Actuator_Compensation_and_Excitation_Scaling", "RefCompensationScaling", "64229bf61d282aae6307f46aab02599abaf988d81610d9c0dcc7d2e23c7c0e26"),
    164: ("Amplitude_Regulator", "RefRegulator", "2d6758a0ccd4ba30ebcec5a3b4063bf928fbf4c2950be0e552808a80c9a2a395"),
    101: ("Fourier_Command_Generator", "RefWaveform", "787ff172fabe5d43eba1851631d77cc56c4cadd9ce8a2533fb083c2b14cd16c3"),
    118: ("Predictive_Constraint_Governor", "RefGovernor", "4e0b19b81e734ce5bba702af3cf3848da6d36ab5af8e01b2461c28a546cab6f5"),
    140: ("Low_Amplitude_Protection", "RefProtection", "b938d1d745ca39e3924ec4753e24e06ba27d2227a5c2c64698263f4b690fc85c"),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_inventory() -> dict[str, str]:
    sources = {}
    for path in sorted(HERE.iterdir()):
        if path.suffix not in {".m", ".py", ".c", ".h"}:
            continue
        contents = path.read_bytes()
        if not contents:
            raise RuntimeError(f"Empty source: {path}")
        sources[path.name] = hashlib.sha256(contents).hexdigest()
    if not sources:
        raise RuntimeError("No source files found")
    return sources


def quote(path: Path) -> str:
    return str(path).replace("'", "''")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    input_path, output_path = args.input.resolve(), args.output.resolve()
    if output_path.exists():
        raise RuntimeError(f"Output already exists: {output_path}")
    before = source_inventory()
    if digest(MODEL) != EXPECTED_MODEL or digest(LOOKUP) != EXPECTED_LOOKUP:
        raise RuntimeError("Model or scheduler lookup hash mismatch")
    input_hash = digest(input_path)
    with tempfile.TemporaryDirectory(prefix="stage8b-reference-") as directory:
        temp = Path(directory)
        with zipfile.ZipFile(MODEL) as archive:
            for number, (original, alias, expected) in CHARTS.items():
                root = ET.fromstring(archive.read(f"simulink/stateflow/chart_{number}.xml"))
                scripts = [p for p in root.iter("P") if p.get("Name") == "script"]
                if len(scripts) != 1:
                    raise RuntimeError(f"Unexpected chart source count: {number}")
                source = "".join(scripts[0].itertext())
                if hashlib.sha256(source.encode()).hexdigest() != expected:
                    raise RuntimeError(f"Chart hash mismatch: {number}")
                if source.count(original + "(") != 1:
                    raise RuntimeError(f"Cannot safely rename chart: {number}")
                (temp / f"{alias}.m").write_text(
                    source.replace(original + "(", alias + "(", 1), encoding="utf-8"
                )
        command = (
            f"addpath('{quote(HERE)}'); reference_pipeline('{quote(input_path)}',"
            f"'{quote(LOOKUP)}','{quote(temp)}','{quote(output_path)}')"
        )
        env = os.environ.copy()
        env["MATLAB_PREFDIR"] = str(temp / "preferences")
        print(json.dumps({"source_before": before, "input_sha256": input_hash}), flush=True)
        try:
            subprocess.run([str(MATLAB), "-batch", command], cwd=temp, env=env, check=True)
        finally:
            if source_inventory() != before or digest(input_path) != input_hash:
                raise RuntimeError("Source or input changed during reference execution; stop")
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError("Reference output missing or empty")
    print(json.dumps({"source_after": before, "output_sha256": digest(output_path)}))


if __name__ == "__main__":
    main()
