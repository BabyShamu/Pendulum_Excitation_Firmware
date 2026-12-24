"""Replay archived PLL inputs through hash-verified independent chart copies."""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
MODEL = ROOT.parent.parent / "Thesis" / "04_Simscape" / "Models" / (
    "Pendulum_Release_Mechanism_Simscape_Model.slx"
)
MATLAB = Path(r"C:\Program Files\MATLAB\R2026b\bin\matlab.exe")
EXPECTED_CHART = "ca74c8448ed08e77e1f0cbbf3be4a9b02ba9f89f4eb0b999785646c391b44666"


def sources() -> dict[str, str]:
    result = {}
    for path in sorted(HERE.iterdir()):
        if path.suffix not in {".m", ".py", ".c", ".h"}:
            continue
        content = path.read_bytes()
        if not content:
            raise RuntimeError(f"Source unexpectedly empty: {path}")
        result[path.name] = hashlib.sha256(content).hexdigest()
    if not result:
        raise RuntimeError("No validation sources found")
    return result


def quote(path: Path) -> str:
    return str(path).replace("'", "''")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=HERE / "pll_archive_comparison.csv")
    output = parser.parse_args().output.resolve()
    before = sources()
    with zipfile.ZipFile(MODEL) as archive:
        root = ET.fromstring(archive.read("simulink/stateflow/chart_152.xml"))
        scripts = [p for p in root.iter("P") if p.get("Name") == "script"]
        if len(scripts) != 1:
            raise RuntimeError("Expected exactly one PLL chart script")
        script = "".join(scripts[0].itertext())
    actual = hashlib.sha256(script.encode("utf-8")).hexdigest()
    if actual != EXPECTED_CHART:
        raise RuntimeError(f"Unexpected PLL chart hash: {actual}")
    work = Path(tempfile.mkdtemp(prefix="stage8b-v2-pll-"))
    for name in ("PLLDirect", "PLLDelayed"):
        if script.count("Adaptive_PLL(") != 1:
            raise RuntimeError("Cannot safely rename PLL chart")
        (work / f"{name}.m").write_text(
            script.replace("Adaptive_PLL(", f"{name}(", 1), encoding="utf-8"
        )
    if output.exists():
        raise RuntimeError(f"Refusing to overwrite existing output: {output}")
    data = ROOT / "validation" / "adaptive_pll" / "data"
    command = (
        f"addpath('{quote(work)}'); addpath('{quote(HERE)}'); "
        f"probe_pll('{quote(data)}','{quote(output)}');"
    )
    env = os.environ.copy()
    env["MATLAB_PREFDIR"] = str(work / "preferences")
    print(f"CHART_SHA256={actual}", flush=True)
    print(f"SOURCE_SHA256_BEFORE={before}", flush=True)
    try:
        subprocess.run([str(MATLAB), "-batch", command], cwd=work, env=env, check=True)
    finally:
        after = sources()
        print(f"SOURCE_SHA256_AFTER={after}", flush=True)
        if after != before:
            raise RuntimeError("Source changed during execution; stop and investigate")


if __name__ == "__main__":
    main()
