"""Re-encode the exact validated dictionary values as C double literals."""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

DICTIONARY_SHA256 = "2a7902021ffcb524c17d8c8565b5346a383aa5941341e02b125a63d1247eb9c6"
CSV_SHA256 = "2da0b7a2035c3f2f3b1081ad954cd86afcc75d67714c7de7deaeff7f6f024d0e"
NAMES = {
    "Fourier_Amplitude_Grid_rad": ("1*31", 31),
    "Fourier_Stroke_Grid_mm": ("1*8", 8),
    "Fourier_LP3_Table": ("31*8*3", 744),
    "Fourier_LP5_Table": ("31*8*5", 1240),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_values(dictionary: Path, source_csv: Path) -> dict[str, list[float]]:
    if digest(dictionary) != DICTIONARY_SHA256 or digest(source_csv) != CSV_SHA256:
        raise ValueError("Reference dictionary or coefficient CSV SHA-256 mismatch")
    with zipfile.ZipFile(dictionary) as archive:
        root = ET.fromstring(archive.read("data/chunk0.xml"))
    values: dict[str, list[float]] = {}
    for obj in root.iter("Object"):
        name = obj.find("P[@Name='Name']")
        value = obj.find("P[@Name='Value']/Element/P[@Name='Value']")
        if name is None or value is None or name.text not in NAMES:
            continue
        if name.text in values:
            raise ValueError(f"Duplicate dictionary entry {name.text}")
        shape, count = NAMES[name.text]
        numbers = [float(item) for item in (value.text or "").split()]
        if (value.get("Class") != "double" or value.get("Dimension") != shape
                or len(numbers) != count or not all(map(math.isfinite, numbers))):
            raise ValueError(f"Unexpected dictionary representation for {name.text}")
        values[name.text] = numbers
    if set(values) != set(NAMES):
        raise ValueError("Missing scheduler dictionary entries")

    with source_csv.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    amplitudes = values["Fourier_Amplitude_Grid_rad"]
    strokes = values["Fourier_Stroke_Grid_mm"]
    if strokes != [0.0, 2.5, 5.0, 7.5, 10.0, 15.0, 20.0, 30.0]:
        raise ValueError("Unexpected stroke grid")
    if any(left >= right for left, right in zip(amplitudes, amplitudes[1:])):
        raise ValueError("Amplitude grid is not strictly increasing")
    for mode in (3, 5):
        family = f"LP{mode}"
        selected = [row for row in rows
                    if row["Waveform"] == family and row["Scenario"] == "HC_A2"]
        if len(selected) != 217:
            raise ValueError(f"Unexpected source row count for {family}")
        turning = sorted({float(row["Amplitude_deg"]) for row in selected})
        if len(turning) != len(amplitudes):
            raise ValueError(f"Unexpected amplitude grid for {family}")
        index = {(float(row["Amplitude_deg"]), float(row["ExcitationAmplitude_mm"])): row
                 for row in selected}
        if len(index) != len(selected):
            raise ValueError(f"Duplicate source row in {family}")
        table = values[f"Fourier_{family}_Table"]
        for i, angle in enumerate(turning):
            for k, stroke in enumerate(strokes):
                row = index[(angle, stroke)] if stroke else None
                if row is not None and float(row["FundamentalAmplitude_rad"]) != amplitudes[i]:
                    raise ValueError(f"Amplitude grid differs for {family}")
                for h in range(mode):
                    expected = float(row[f"c{2 * h + 1}_mm"]) if row else 0.0
                    if table[i + 31 * k + 31 * 8 * h] != expected:
                        raise ValueError(f"Coefficient differs for {family}: {i}, {k}, {h}")
    return values


def render(values: dict[str, list[float]]) -> str:
    lines = [
        "/* Exact double values re-encoded from the validated dictionary. */",
        "#ifndef FOURIER_SCHEDULER_TABLES_H",
        "#define FOURIER_SCHEDULER_TABLES_H",
        "",
        "#define FOURIER_AMPLITUDE_COUNT 31U",
        "#define FOURIER_STROKE_COUNT 8U",
        "",
    ]
    for name, symbol in (
        ("Fourier_Amplitude_Grid_rad", "fourier_amplitudes"),
        ("Fourier_Stroke_Grid_mm", "fourier_strokes"),
        ("Fourier_LP3_Table", "fourier_lp3"),
        ("Fourier_LP5_Table", "fourier_lp5"),
    ):
        lines.append(f"static const double {symbol}[{len(values[name])}] = {{")
        for value in values[name]:
            literal = format(value, ".17g")
            if "." not in literal and "e" not in literal:
                literal += ".0"
            lines.append(f"    {literal},")
        lines.extend(("};", ""))
    lines.extend(("#endif", ""))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dictionary", required=True, type=Path)
    parser.add_argument("--source-csv", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    text = render(load_values(args.dictionary, args.source_csv))
    with args.output.open("x", encoding="ascii", newline="\n") as stream:
        stream.write(text)


if __name__ == "__main__":
    main()
