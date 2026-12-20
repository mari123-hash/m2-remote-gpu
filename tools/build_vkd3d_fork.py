#!/usr/bin/env python3
"""VKD3D-Proton v3.2 フォーク (M2 緩和パッチ) の Linux クロスビルド再現スクリプト。

sudo / システム変更なし。ツールチェーンは DXVK フォークと共通
(~/workspace/tools/dxvk-toolchain/ の llvm-mingw + glslang、
venv ~/workspace/tools/dxvk-build-venv の Meson/Ninja)。
VKD3D ソース・ビルド・成果物は <repo>/vkd3d-fork/ (gitignore 対象)。

使い方:
  python3 tools/build_vkd3d_fork.py --dry-run   # 手順表示のみ
  python3 tools/build_vkd3d_fork.py             # 取得→パッチ→ビルド→成果物確認
  python3 tools/build_vkd3d_fork.py --skip-download --jobs 4

固定入力 (2026-12-20 実測取得):
  VKD3D-Proton https://github.com/HansKristian-Work/vkd3d-proton.git tag v3.2
              commit 16ff748bd71a8662ac993fdf66f79370357608c4
              (LGPL-2.1-or-later。LICENSE/COPYING/AUTHORS 保持、改変版明記)
  公式リリース vkd3d-proton-3.2.tar.zst (無改変 DLL 同梱、A/B 比較用)
              sha256 48c7bec7ce0846d045d97998a66a9d1a34bc7643ef6dae75a3cb81e810d08d9b
  llvm-mingw / glslang / meson / ninja は tools/build_dxvk_fork.py と共通・同版。

成果物は d3d12.dll + d3d12core.dll のみ。dxgi.dll は VKD3D-Proton では
ビルドされず、DXVK フォーク版 (dxvk-fork/artifacts/dxgi.dll) か
Windows システム dxgi を使う (Proton の標準構成)。
"""
import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOLS = Path.home() / "workspace" / "tools"
TOOLCHAIN = TOOLS / "dxvk-toolchain"
VENV = TOOLS / "dxvk-build-venv"
FORK = REPO / "vkd3d-fork"
SRC = FORK / "vkd3d-proton-3.2"
BUILD = FORK / "build64"
ARTIFACTS = FORK / "artifacts"
PATCH = REPO / "vkd3d-patches" / "0001-relax-required-features-m2.patch"

VKD3D_URL = "https://github.com/HansKristian-Work/vkd3d-proton.git"
VKD3D_TAG = "v3.2"
VKD3D_COMMIT = "16ff748bd71a8662ac993fdf66f79370357608c4"
RELEASE_URL = ("https://github.com/HansKristian-Work/vkd3d-proton/releases/"
               "download/v3.2/vkd3d-proton-3.2.tar.zst")
RELEASE_SHA256 = "48c7bec7ce0846d045d97998a66a9d1a34bc7643ef6dae75a3cb81e810d08d9b"

LLVM_MINGW_NAME = "llvm-mingw-20261215-ucrt-ubuntu-22.04-x86_64"
GLSLANG_NAME = "glslang-16.7.0"

DRY = False


def run(cmd, cwd=None, env=None):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    if DRY:
        return
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env)
    if r.returncode != 0:
        sys.exit(f"FAILED ({r.returncode}): {' '.join(str(c) for c in cmd)}")


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pe_machine(path):
    """PE ヘッダから machine type を読む (0x8664 = x86-64)。"""
    data = Path(path).read_bytes()[:4096]
    if data[:2] != b"MZ":
        return None
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe_off:pe_off + 4] != b"PE\0\0":
        return None
    return struct.unpack_from("<H", data, pe_off + 4)[0]


def main():
    global DRY
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="手順表示のみ")
    ap.add_argument("--skip-download", action="store_true",
                    help="公式リリース tarball 取得を省略")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    args = ap.parse_args()
    DRY = args.dry_run

    mingw = TOOLCHAIN / LLVM_MINGW_NAME
    glslang_bin = TOOLCHAIN / GLSLANG_NAME / "bin"
    if not DRY and not (mingw / "bin").exists():
        sys.exit("llvm-mingw not found; run tools/build_dxvk_fork.py first")

    # 公式リリース tarball (無改変 DLL、sha256 固定)
    if not args.skip_download:
        dest = FORK / "dl" / "vkd3d-proton-3.2.tar.zst"
        if dest.exists():
            print(f"exists: {dest}")
        elif DRY:
            print(f"+ download {RELEASE_URL} -> {dest}")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            print(f"download {RELEASE_URL} -> {dest}", flush=True)
            urllib.request.urlretrieve(RELEASE_URL, dest)
        if not DRY:
            actual = sha256_of(dest)
            print(f"sha256 {dest.name}: {actual}")
            if actual != RELEASE_SHA256:
                sys.exit(f"sha256 mismatch: {actual} != {RELEASE_SHA256}")

    # ソース取得 (submodule 込み) と固定コミット確認
    if not (SRC / ".git").exists():
        FORK.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--branch", VKD3D_TAG, "--recurse-submodules",
             VKD3D_URL, SRC])
    if not DRY:
        head = subprocess.run(["git", "-C", str(SRC), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        print(f"VKD3D HEAD: {head}")
        if head != VKD3D_COMMIT:
            sys.exit(f"VKD3D commit mismatch: {head} != {VKD3D_COMMIT}")
        subs = subprocess.run(["git", "-C", str(SRC), "submodule", "status",
                               "--recursive"], capture_output=True, text=True)
        print(subs.stdout, end="")

    # 緩和パッチ適用 (適用済みならスキップ)
    if DRY:
        print(f"+ git -C {SRC} apply {PATCH}  (適用済みならスキップ)")
    else:
        rev = subprocess.run(["git", "-C", str(SRC), "apply", "--reverse",
                              "--check", str(PATCH)], capture_output=True)
        if rev.returncode == 0:
            print("patch already applied")
        else:
            run(["git", "-C", SRC, "apply", PATCH])

    # Meson クロスファイル (llvm-mingw clang + widl + glslangValidator)
    cross = FORK / "cross-llvm-mingw64.txt"
    b = mingw / "bin"
    cross_text = f"""[binaries]
c = '{b}/x86_64-w64-mingw32-clang'
cpp = '{b}/x86_64-w64-mingw32-clang++'
ar = '{b}/x86_64-w64-mingw32-ar'
strip = '{b}/x86_64-w64-mingw32-strip'
windres = '{b}/x86_64-w64-mingw32-windres'
widl-mingw-tools-fallback = '{b}/x86_64-w64-mingw32-widl'
glslangValidator = '{glslang_bin}/glslangValidator'

[properties]
needs_exe_wrapper = true

[host_machine]
system = 'windows'
cpu_family = 'x86_64'
cpu = 'x86_64'
endian = 'little'
"""
    if DRY:
        print(f"+ write {cross}:\n{cross_text}")
    else:
        FORK.mkdir(parents=True, exist_ok=True)
        cross.write_text(cross_text)

    env = dict(os.environ)
    env["PATH"] = f"{VENV}/bin:{b}:{glslang_bin}:{env['PATH']}"
    if not (BUILD / "build.ninja").exists():
        run([VENV / "bin" / "meson", "setup", BUILD, SRC,
             "--cross-file", cross, "--buildtype", "release",
             "-Denable_tests=false"], env=env)
    run([VENV / "bin" / "meson", "compile", "-C", BUILD, "-j", str(args.jobs)],
        env=env)

    # 成果物収集 + PE / サイズ / sha256 確認 (LICENSE/COPYING/AUTHORS 同梱)
    if DRY:
        print(f"+ copy d3d12.dll/d3d12core.dll + LICENSE/COPYING/AUTHORS "
              f"-> {ARTIFACTS} (PE 0x8664 確認)")
        return
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    for name in ("d3d12.dll", "d3d12core.dll"):
        found = list(BUILD.rglob(name))
        if not found:
            sys.exit(f"artifact not found in build dir: {name}")
        dest = ARTIFACTS / name
        shutil.copy2(found[0], dest)
        machine = pe_machine(dest)
        print(f"{dest}: {dest.stat().st_size} bytes, "
              f"PE machine=0x{machine:04x}, sha256={sha256_of(dest)}")
        if machine != 0x8664:
            sys.exit(f"{name}: not x86-64 PE (machine=0x{machine:04x})")
    for name in ("LICENSE", "COPYING", "AUTHORS"):
        shutil.copy2(SRC / name, ARTIFACTS / name)
    print("OK: fork DLLs in", ARTIFACTS)


if __name__ == "__main__":
    main()
