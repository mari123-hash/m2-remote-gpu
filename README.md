# M2 Remote GPU

![Status: Archived](https://img.shields.io/badge/status-archived-lightgrey)
![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Platforms: Windows | macOS](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS-informational)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)

> **Status: Archived — Experimental Proof of Concept (2026-12-20).**
>
> This was a two-day experiment (2026-12-19 to 2026-12-20) to run
> Windows games on an old junk PC (Xeon E3-1225 v2, Quadro 600,
> DDR3 6 GB) with GPU work offloaded over wired LAN to a MacBook Air
> M2, external-GPU style. It was explicitly **not** remote desktop
> and **not** game streaming: the game process, CPU work, physics,
> and storage stayed on Windows, while rendering commands were
> forwarded to the Mac and the picture was shown on the Mac side.
>
> It is published as research material, not as a usable product.
> **No real game ever rendered through it.** Development has stopped;
> issues and pull requests are unlikely to be acted on.

## What was proven on real hardware

- **Mac GPU execution.** A triangle rendered through MoltenVK 1.4.2
  on the Apple M2 matched the software reference exactly
  (8,192 non-black pixels).
- **End-to-end remote drawing.** Windows → wired LAN → Mac GPU →
  Mac browser display worked for the project's own test scenes:
  a textured, rotating quad (client-supplied SPIR-V plus an MVP
  constant buffer), a depth test whose result was independent of
  draw order, and a 100-cube benchmark at 1280×1024
  (ack p50 ≈ 1.6 ms, ≈ 316 protocol bytes per frame).
- **Transport headroom.** Windows → Mac upload measured
  945 Mbit/s on the wired LAN; round-trip time p50 was ≈ 0.42 ms.
  Synchronous per-frame acknowledgements were not the bottleneck
  at test-scene scale.
- **A custom virtual Vulkan ICD.** A CRT-free, cross-compiled
  Windows DLL enumerates through the real Vulkan loader as
  "Apple M2 (M2RG stub)", connects to the Mac receiver, records
  Vulkan commands, field-encodes them (the `VK_SUBMIT` message),
  and those commands executed on the M2 and were displayed.
- **The DXVK gap is small and precisely known.** Against DXVK
  3.2.1's hard requirements, MoltenVK on the M2 is missing exactly
  five items: `geometryShader`, `shaderCullDistance`,
  `robustBufferAccess2`, `nullDescriptor`, and
  `VK_EXT_depth_clip_enable`. The virtual ICD declares measured
  capabilities only — it never inflates them — and fork patches
  that relax those requirements in DXVK and VKD3D-Proton are
  included in `dxvk-patches/` and `vkd3d-patches/`.

## What never worked

- **No existing game (DX11 or DX12) ever rendered.** The furthest
  point was Assetto Corsa reaching "Frame 6" (a black frame) on
  the Mac display before disconnecting. Earlier attempts failed
  at Vulkan instance creation because the Windows Vulkan loader
  1.3.204 silently ignores `VK_DRIVER_FILES` (support for it
  arrived in 1.3.207); the legacy `VK_ICD_FILENAMES` variable is
  required on that loader.
- **DX12 / Cyberpunk-class titles were judged impossible** on this
  hardware: the declared Direct3D feature level tops out at 11_0,
  and the host CPU/RAM are below those games' minimum specs even
  with perfect GPU offload. See `docs/cyberpunk-verdict.md`.
- **Implemented or evaluated, but never verified on hardware:**
  compute dispatch, multiple descriptor sets, KosmicKrisp on the
  M2, direct Metal display (the browser presenter is a provisional
  outlet), descriptor-path drawing through a real game, and
  long-term stability of the Mac's USB Ethernet adapter.

## Why publish it

The research notes — transport options (including why a USB
direct link was ruled out), the graphics stack, DXVK/VKD3D
requirements versus measured M2 capabilities — plus the virtual
ICD, the command-recording protocol, and the honest measurement
log may save the next person time. `PROGRESS.md` is the full
chronological record, including dead ends.

Most documents under `docs/` and `PROGRESS.md` are written in
Japanese; this README is the English summary. Measurements,
dates, and verdicts are stated as recorded during the experiment.

## How it works

```
Windows game
  → DXVK / VKD3D-Proton (DirectX → Vulkan translation, forked)
  → virtual Vulkan ICD (this repo, icd/) — records and encodes
  → TCP over wired LAN (this repo, src/m2rg/)
  → Mac receiver — executes on the M2 via MoltenVK
  → Mac-side display (browser presenter; direct Metal was planned)
```

The wire protocol frames each message with a magic, version,
type, sequence number, payload length, and CRC32. Persistent
resources (buffers, textures, shaders) are uploaded once; per
frame, the client sends a small command batch and waits for a
present acknowledgement. `VK_SUBMIT` carries field-encoded
Vulkan commands — no raw pointers or struct padding cross the
wire. There is **no authentication**: run it only on a trusted
local network.

```mermaid
flowchart LR
  G[Windows game] --> D[DXVK / VKD3D-Proton fork]
  D --> I[Virtual Vulkan ICD]
  I -->|TCP over wired LAN| R[Mac receiver]
  R --> M[MoltenVK on Apple M2]
  M --> S[Mac-side display]
```

## Measured results (real hardware)

| Measurement | Result | Notes |
|---|---|---|
| LAN upload, Windows → Mac | 945 Mbit/s | Wired LAN, protocol included |
| Round-trip time | p50 ≈ 0.42 ms | Small messages |
| 100-cube bench, 1280×1024 | ack p50 ≈ 1.6 ms | ≈316 protocol bytes/frame |
| Triangle pixel check | 8,192 non-black px | Exact match with software reference |

## Proven / failed / unverified

| Area | Status |
|---|---|
| M2 GPU execution via MoltenVK | ✅ Proven |
| Windows → LAN → Mac GPU → display (own test scenes) | ✅ Proven |
| Virtual Vulkan ICD enumeration + command forwarding | ✅ Proven |
| Existing DX11/DX12 game rendering | ❌ Never succeeded (furthest: black Frame 6, then disconnect) |
| DX12 / Cyberpunk-class titles | ❌ Judged impossible on this hardware |
| Compute dispatch, multiple descriptor sets | ⚠️ Implemented, unverified on hardware |
| KosmicKrisp on M2, direct Metal display | ⚠️ Evaluated/planned, unverified |

## If you want to continue this research

Open problems, roughly in order: get a real DX11 title past
initialization to first non-black frame (descriptor-path drawing
through DXVK is the main unknown); verify compute dispatch and
multiple descriptor sets on hardware; measure KosmicKrisp on the
M2 (it may remove the need for DXVK requirement relaxation);
replace the browser presenter with direct Metal presentation to
eliminate readback; add authentication before any non-trusted
network use. Start from `docs/init-reachability-audit.md`,
`docs/dxvk-requirements.md`, and `PROGRESS.md`.

## Repository layout

- `src/m2rg/` — protocol, client, receiver, software and Vulkan
  renderers, browser presenter (Python 3.9+, standard library only).
- `icd/` — the virtual Vulkan ICD (C) and its measured capability
  declaration (`icd_capabilities.json`).
- `tools/` — benchmarks, hardware probes, one-click launchers,
  ICD/DXVK/VKD3D build scripts, and the zip builder.
- `tests/` — the test suite (215 tests at archive time).
- `docs/` — research notes, requirement analyses, design records,
  and the real-hardware checklist (mostly Japanese).
- `dxvk-patches/`, `vkd3d-patches/` — requirement-relaxation
  patches for DXVK (zlib) and VKD3D-Proton (LGPL).
- `dx11_test/` — a small Win32 + D3D11 test application skeleton.
- `PROGRESS.md` — chronological experiment log (Japanese).

Third-party binaries (DXVK/VKD3D DLLs, built ICD) are **not**
included in this repository; the build scripts fetch upstream
sources and record their licenses.

## Running the tests and benchmarks

From the repository root, with Python 3.9+ and the standard
library only:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 tools/bench.py --transport memory
PYTHONPATH=src python3 tools/bench.py --transport tcp
PYTHONPATH=src python3 tools/triangle_png.py triangle.png
```

The benchmark starts its own receiver thread; TCP uses an
ephemeral loopback port with `TCP_NODELAY`. These numbers include
Python scheduling and copying costs, and no GPU is involved.

## Hardware test (unverified end state)

The final one-click procedure was never confirmed to render a
game. For reference: build a versioned ZIP with
`python3 tools/make_zip.py --require-artifacts`, extract it on
both machines, double-click `START-Mac.command` on the Mac, then
`START-Windows.bat` on Windows, and keep both windows open until
the game and launcher exit. Logs land on the desktop as
`m2rg-log.txt` (Windows) and `m2rg-mac-log.txt` (Mac). Details
are in `docs/real-hardware-checklist.md` (Japanese).

## Key documents

Most are in Japanese; measurements and verdicts are as recorded.

- [Design](docs/design.md) · [DXVK requirements](docs/dxvk-requirements.md) · [VKD3D requirements](docs/vkd3d-requirements.md)
- [M2 Vulkan capability verdict](docs/vulkaninfo-m2-verdict.md) · [Cyberpunk verdict](docs/cyberpunk-verdict.md)
- [Transport research](docs/research-transport.md) · [Graphics stack research](docs/research-graphics-stack.md) · [Remote GPU research](docs/research-remote-gpu.md)
- [LAN benchmark](docs/net-bench-20261219.md) · [Init reachability audit](docs/init-reachability-audit.md) · [Hardware checklist](docs/real-hardware-checklist.md)
- [Full experiment log](PROGRESS.md)

## License

Original code in this repository is MIT-licensed; see `LICENSE`.
`dxvk-patches/` contains modifications of DXVK (zlib license) and
`vkd3d-patches/` contains modifications of VKD3D-Proton (LGPL);
those patches remain under their upstream licenses.
