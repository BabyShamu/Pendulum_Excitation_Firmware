"""Verify earlier validation inventories and the disconnected ARM build."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SESSION = Path.home() / ".copilot" / "session-state" / "6188c93d-d4a9-4be1-9a2c-4b9076dbea28" / "files"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    out = HERE / "preservation.json"
    if out.exists():
        raise RuntimeError("Preservation output already exists")
    checks = {}
    for name in ("stage3-baseline-hashes.json", "stage3-diagnostic-hashes.json",
                 "stage4-baseline-hashes.json", "stage8a-preservation.json", "stage8b-baseline.json"):
        entries = json.loads((SESSION / name).read_text(encoding="utf-8"))
        for path, expected in entries.items():
            if digest(Path(path)) != expected:
                raise RuntimeError(f"Preservation mismatch: {path}")
        checks[name] = len(entries)
    stage8b = ROOT / "validation" / "stage8b_v2"
    final = json.loads((stage8b / "final_manifest.json").read_text(encoding="utf-8"))
    for name, entry in final["artifacts_excluding_self_and_caches"].items():
        path = stage8b / name
        if path.stat().st_size != entry["bytes"] or digest(path) != entry["sha256"]:
            raise RuntimeError(f"Stage 8B artifact mismatch: {name}")
    for name in ("model", "dictionary", "scheduler_table"):
        entry = final["reference"][name]
        if digest(Path(entry["path"])) != entry["sha256"]:
            raise RuntimeError(f"Reference mismatch: {name}")
    history = Path.home() / "AppData" / "Local" / "Temp" / (
        "1798088460597-copilot-tool-output-17060-eb2e3493-0084-4447-aa1b-463280b6111f.txt")
    rows = re.findall(r"^FILE (validation\\stage8b\\results\\\S+) bytes (\d+).*? sha256 ([a-f0-9]{64})",
                      history.read_text(encoding="utf-8"), re.M)
    if len(rows) != 50:
        raise RuntimeError("Historical result inventory incomplete")
    for path, size, expected in rows:
        path = ROOT / path
        if path.stat().st_size != int(size) or digest(path) != expected:
            raise RuntimeError(f"Historical result mismatch: {path}")
    db = (Path.home() / ".copilot" / "session-store.db").as_uri() + "?mode=ro"
    with sqlite3.connect(db, uri=True) as connection:
        row = connection.execute(
            "select assistant_response from turns where session_id=? and turn_index=?",
            ("6188c93d-d4a9-4be1-9a2c-4b9076dbea28", 31)).fetchone()
    if row is None:
        raise RuntimeError("Historical timestamp inventory unavailable")
    entries = re.findall(r"^\| \[([^\]]+)\]\(<(C:/[^>]+/validation/stage8b/[^>]+)>\) \| (\d+) \| (\d\d:\d\d:\d\d) \|", row[0], re.M)
    files = [p for p in (ROOT / "validation" / "stage8b").rglob("*") if p.is_file()]
    if len(entries) != 57 or len(files) != 57 or sum(int(x[2]) == 0 for x in entries) != 7:
        raise RuntimeError("Historical file/placeholder inventory changed")
    for name, path, size, time in entries:
        stat = Path(path.replace("/", "\\")).stat()
        observed = dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone(dt.timedelta(hours=2))).strftime("%Y-%m-%d %H:%M:%S")
        if stat.st_size != int(size) or observed != "2026-12-24 " + time:
            raise RuntimeError(f"Historical timestamp or size mismatch: {name}")
    build = HERE / "build"
    manifest = json.loads((build / "manifest.json").read_text(encoding="utf-8"))
    for name, entry in manifest["artifacts"].items():
        path = build / name
        if path.stat().st_size != entry["bytes"] or digest(path) != entry["sha256"]:
            raise RuntimeError(f"ARM build artifact mismatch: {name}")
    for name, expected in manifest["source_sha256"].items():
        if digest(Path(name)) != expected:
            raise RuntimeError(f"ARM build source mismatch: {name}")
    checks.update(stage8b_v2_artifacts=len(final["artifacts_excluding_self_and_caches"]),
                  historical_hashes=len(rows), historical_timestamps=len(entries),
                  historical_placeholders=7, arm_build_artifacts=len(manifest["artifacts"]),
                  stage8b_final_manifest_sha256=digest(stage8b / "final_manifest.json"),
                  arm_build_manifest_sha256=digest(build / "manifest.json"))
    with out.open("x", encoding="utf-8") as stream:
        json.dump(checks, stream, indent=2)
        stream.write("\n")
    print(json.dumps(checks, indent=2))


if __name__ == "__main__":
    main()
