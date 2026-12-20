#!/usr/bin/env python3
"""Build the distributable m2-remote-gpu-<version>.zip with content verification.

Includes the source tree plus prebuilt artifacts when present:
  build-icd/               virtual ICD DLL + manifest
  dxvk/                    stock DXVK DLLs (A/B test, stock side)
  dxvk-fork/artifacts/     fork DXVK DLLs (A/B test, fork side)
  vkd3d-fork/artifacts/    fork VKD3D DLLs, if built

Excludes dxvk-fork / vkd3d-fork sources and build trees (only their
artifacts/ directories ship), .git, __pycache__, venvs and local
outputs. The zip contains a single top-level m2-remote-gpu/ folder so
it extracts the way docs/real-hardware-checklist.md expects.

Usage:
  python3 tools/make_zip.py [--root DIR] [--out PATH] [--list-only]

Defaults: --root is the repository root (parent of tools/), --out is
~/workspace/your_files/m2-remote-gpu-<version>.zip when that directory exists,
else ./m2-remote-gpu-<version>.zip. Verification re-opens the zip and checks:
required entries present, no excluded paths leaked in, every entry
under the top-level folder, and CRCs readable. Exit code is non-zero
on any verification failure; missing optional artifacts are reported
as warnings, not failures (a source-only zip is still useful), but
--require-artifacts turns them into failures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime, timezone
import sys
import zipfile
from pathlib import Path

TOP = "m2-remote-gpu"

REQUIRED = (
    "build-icd/m2rg_icd.dll", "build-icd/m2rg_icd.json",
    "dxvk/d3d11.dll", "dxvk/dxgi.dll",
    "dxvk-fork/artifacts/d3d11.dll", "dxvk-fork/artifacts/dxgi.dll",
    "vkd3d-fork/artifacts/d3d12.dll", "vkd3d-fork/artifacts/d3d12core.dll",
)
LAUNCHERS = ("START-Windows.bat", "START-Mac.command")


def git(root, *args):
    try:
        return subprocess.check_output(
            ["git", "-C", str(root), *args], stderr=subprocess.DEVNULL,
            text=True, errors="replace").strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def default_output(version):
    folder = Path.home() / "workspace" / "your_files"
    return (folder if folder.is_dir() else Path.cwd()) / f"{TOP}-{version}.zip"


def record(path, data):
    return dict(path=path, size=len(data), sha256=hashlib.sha256(data).hexdigest())


def presence(names, paths):
    return {path: f"{TOP}/{path}" in names for path in paths}


# Directories shipped wholesale when present (relative to root).
INCLUDE_DIRS = ["src", "tools", "tests", "docs", "icd", "dx11_test",
                "dxvk-patches"]
INCLUDE_FILES = ["README.md", "PROGRESS.md", ".gitignore"]
# Prebuilt artifacts: shipped when present, warned about when absent.
ARTIFACT_DIRS = ["build-icd", "dxvk", "dxvk-fork/artifacts",
                 "vkd3d-fork/artifacts"]
# Never shipped, even inside included directories.
EXCLUDE_PARTS = {".git", "__pycache__", ".venv", "node_modules"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".zip", ".png.tmp"}
EXCLUDE_NAMES = {"lan-triangle.png", "monitor.png", "triangle.png",
                 "triangle-mac.png", ".DS_Store"}
# Fork source/build trees: only artifacts/ may ship (enforced by
# construction above and re-checked in verify()).
FORK_TREES = ("dxvk-fork", "vkd3d-fork")


def is_excluded(rel: Path) -> bool:
    if any(part in EXCLUDE_PARTS for part in rel.parts):
        return True
    if rel.suffix in EXCLUDE_SUFFIXES or rel.name in EXCLUDE_NAMES:
        return True
    return False


def collect(root: Path):
    """Return (entries, warnings): entries are (arcname, source Path)."""
    entries = []
    warnings = []
    for name in INCLUDE_FILES:
        src = root / name
        if src.is_file():
            entries.append((f"{TOP}/{name}", src))
        else:
            warnings.append(f"missing file: {name}")
    for name in INCLUDE_DIRS + ARTIFACT_DIRS:
        base = root / name
        if not base.is_dir():
            if name in ARTIFACT_DIRS:
                warnings.append(f"missing artifact dir: {name}/ "
                                "(zip will not contain it)")
            else:
                warnings.append(f"missing dir: {name}/")
            continue
        found = 0
        for src in sorted(base.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(root)
            if is_excluded(rel):
                continue
            entries.append((f"{TOP}/{rel.as_posix()}", src))
            found += 1
        if name in ARTIFACT_DIRS and found == 0:
            warnings.append(f"empty artifact dir: {name}/")
    return entries, warnings


def check_manifest(zf, names, strict):
    problems = []
    manifest = json.loads(zf.read(f"{TOP}/MANIFEST.json"))
    listed = set()
    for item in manifest["files"]:
        path = item["path"]
        name = f"{TOP}/{path}"
        if name in listed or name not in names or item != record(path, zf.read(name)):
            problems.append(f"manifest mismatch: {name}")
        listed.add(name)
    if listed != names - {f"{TOP}/MANIFEST.json"}:
        problems.append("manifest file list differs from archive")
    for key, paths in (("required_artifacts", REQUIRED), ("launchers", LAUNCHERS)):
        actual = presence(names, paths)
        if manifest[key] != actual:
            problems.append(f"manifest mismatch: {key}")
        if strict and not all(actual.values()):
            problems.append(f"missing {key}")
    for path in LAUNCHERS:
        name = f"{TOP}/{path}"
        if name in names:
            if zf.read(name) != zf.read(f"{TOP}/tools/{path}"):
                problems.append(f"launcher copy differs: {path}")
            if path.endswith(".command") and not (zf.getinfo(name).external_attr >> 16 & 0o111):
                problems.append(f"launcher not executable: {path}")
    return problems


def verify(zip_path: Path, expected: list[str], require_artifacts=False) -> list[str]:
    """Re-open the zip; return a list of problems (empty = good)."""
    problems = []
    with zipfile.ZipFile(zip_path) as zf:
        bad_crc = zf.testzip()
        if bad_crc is not None:
            problems.append(f"CRC failure: {bad_crc}")
        names = zf.namelist()
        try:
            problems.extend(check_manifest(zf, set(names), require_artifacts))
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
            problems.append(f"invalid MANIFEST.json or archive data: {exc}")
    name_set = set(names)
    if len(names) != len(name_set):
        problems.append("duplicate entries in zip")
    for name in names:
        if name.startswith(f"{TOP}/{TOP}/"):
            problems.append(f"doubled top folder: {name}")
        if not name.startswith(TOP + "/"):
            problems.append(f"entry outside {TOP}/: {name}")
        rel = Path(name[len(TOP) + 1:])
        if is_excluded(rel):
            problems.append(f"excluded path leaked into zip: {name}")
        for fork in FORK_TREES:
            if rel.parts[:1] == (fork,) and rel.parts[1:2] != ("artifacts",):
                problems.append(f"fork source/build leaked into zip: {name}")
    for arcname in expected:
        if arcname not in name_set:
            problems.append(f"expected entry missing from zip: {arcname}")
    # Sanity anchors the hardware checklist relies on.
    for anchor in (f"{TOP}/VERSION.txt", f"{TOP}/MANIFEST.json",
                   f"{TOP}/tools/lan_triangle.py",
                   f"{TOP}/docs/real-hardware-checklist.md",
                   f"{TOP}/src/m2rg/server.py"):
        if anchor not in name_set:
            problems.append(f"anchor entry missing: {anchor}")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path,
                        default=Path(__file__).resolve().parents[1],
                        help="repository root (default: parent of tools/)")
    parser.add_argument("--out", type=Path, default=None,
                        help="output zip path")
    parser.add_argument("--list-only", action="store_true",
                        help="list what would be included, write nothing")
    parser.add_argument("--require-artifacts", action="store_true",
                        help="require all eight artifacts and both launchers")
    parser.add_argument("--version", help="override generated build version")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    entries, warnings = collect(root)
    for path in LAUNCHERS:
        src = root / "tools" / path
        if src.is_file():
            entries.append((f"{TOP}/{path}", src))
    names = {name for name, _ in entries}
    artifacts = presence(names, REQUIRED)
    launchers = presence(names, LAUNCHERS)
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)
    for path, present in {**artifacts, **launchers}.items():
        if not present:
            print(f"warning: missing required artifact or launcher: {path}", file=sys.stderr)
    if args.require_artifacts and not (all(artifacts.values()) and all(launchers.values())):
        print("error: required artifacts or launchers missing", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc)
    commit = git(root, "rev-parse", "--short", "HEAD") or "nogit"
    dirty = bool(git(root, "status", "--porcelain"))
    version = args.version or f"{now:%Y%m%d}-{commit}" + ("-dirty" if dirty else "")
    out = args.out or default_output(version)
    metadata = dict(version=version, commit=commit, dirty=dirty, built_at=now.isoformat())
    banner = [f"{key}: {value}" for key, value in metadata.items()]
    banner.extend(f"{path}: {'present' if ok else 'missing'}" for path, ok in artifacts.items())
    version_data = ("\n".join(banner) + "\n").encode()
    expected = [name for name, _ in entries] + [f"{TOP}/VERSION.txt", f"{TOP}/MANIFEST.json"]
    print(f"Version {version}, output {out}")
    if args.list_only:
        print(*expected, sep="\n")
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    files = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, src in entries:
            data = src.read_bytes()
            info = zipfile.ZipInfo.from_file(src, name)
            if name in (f"{TOP}/START-Mac.command", f"{TOP}/tools/START-Mac.command"):
                info.create_system = 3
                info.external_attr = 0o100755 << 16
            zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
            files.append(record(name[len(TOP) + 1:], data))
        zf.writestr(f"{TOP}/VERSION.txt", version_data)
        files.append(record("VERSION.txt", version_data))
        # MANIFEST.json excludes itself because its hash would be recursive.
        manifest = dict(**metadata, files=files, required_artifacts=artifacts,
                        launchers=launchers)
        zf.writestr(f"{TOP}/MANIFEST.json", json.dumps(manifest, indent=2))
    problems = verify(out, expected, args.require_artifacts)
    if problems:
        for problem in problems:
            print(f"verify error: {problem}", file=sys.stderr)
        return 1
    print(f"Version {version}: wrote {out} ({out.stat().st_size} bytes), verification OK")
    print(f"Required artifacts: {sum(artifacts.values())}/{len(artifacts)}")
    for path, present in artifacts.items():
        print(f"  artifact: {path} ({'present' if present else 'missing'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
