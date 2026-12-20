"""Print DXVK fork actions from the validated virtual ICD declaration."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from m2rg.icd_caps import load_manifest, validate_manifest


def gap_report(manifest: dict) -> str:
    errors = validate_manifest(manifest)
    if errors:
        raise ValueError("\n".join(errors))
    gaps = manifest["dxvk_fork_relaxations"]
    lines = [f"DXVK 3.2.1 gaps: {len(gaps)}", "Kind       Item                       Fork action"]
    for gap in gaps:
        lines.append(f"{gap['kind']:<10} {gap['item']:<26} {gap['fork_action']}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(gap_report(load_manifest()))
