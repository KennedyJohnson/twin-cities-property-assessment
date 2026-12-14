"""Move a validated staging directory over the live one, one entry at a time.

build_site.py writes site/data.new/ and only calls publish() after validate.check_outputs passes. An
entry being replaced is briefly renamed to <name>.old before the new one moves in, so a failed run
leaves the previous site readable and the published files are never half-written.
"""
import os
import shutil
from pathlib import Path


def publish(stage: Path, dest: Path) -> list[str]:
    stage, dest = Path(stage), Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    moved = []
    for item in sorted(p for p in stage.iterdir() if not p.name.endswith(".old")):
        target, old = dest / item.name, dest / (item.name + ".old")
        if target.exists():
            os.replace(target, old)
        os.replace(item, target)
        if old.is_dir():
            shutil.rmtree(old)
        elif old.exists():
            old.unlink()
        moved.append(item.name)
    shutil.rmtree(stage, ignore_errors=True)
    return moved
