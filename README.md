# ToF-CAD Verification Pipeline

> **Real-world production pipeline** for 3D Time-of-Flight (ToF) sensor integration, CAD data import, mesh simplification, synthetic depth-map generation, and standards-compliant verification — backed by a Claude LLM audit.

[![CI](https://github.com/vedantsuhagiya01-droid/tof-cad-verification/actions/workflows/ci.yml/badge.svg)](https://github.com/vedantsuhagiya01-droid/tof-cad-verification/actions)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)]()

---

## Overview

This project implements a 6-stage pipeline, mirroring the task milestones:

| # | Stage | Description |
|---|-------|-------------|
| 1 | **Sensor Configuration** | Configure real-world ToF sensors (Sony IMX556, TI OPT8320, Infineon MLX75027, PMD Flexx2 …) with validated operating parameters |
| 2 | **CAD Import** | Multi-format import interface (STL, OBJ, PLY, GLTF, STEP) with provenance tracking and unit normalisation |
| 3 | **Mesh Simplification** | QEM decimation, voxel remeshing, and vertex clustering — configurable target face count with Hausdorff error reporting |
| 4 | **Depth-Map Synthesis** | Outer shell extraction + ray-cast rendering using sensor intrinsics → float32 depth image + organised point cloud |
| 5 | **Geometric Verification** | 11 deterministic rule checks across mesh integrity, dimensional geometry, and ToF optical suitability |
| 6 | **LLM Standards Audit** | Claude-powered compliance audit against IEC 61496-1/2, IEC 62061, ISO 13855, ISO 26262, and IEC 61508 |

---

## Sensor Catalog

| Key | Manufacturer | Model | Resolution | Range | Domain |
|-----|-------------|-------|-----------|-------|--------|
| `sony_imx556` | Sony | IMX556 | 640×480 | 0.2–10 m | Automotive |
| `ti_opt8320` | Texas Instruments | OPT8320 | 80×60 | 0.1–4 m | Industrial |
| `infineon_mlx75027` | Infineon (Melexis) | MLX75027 | 640×480 | 0.1–15 m | Automotive |
| `st_vl53l5cx` | STMicroelectronics | VL53L5CX | 8×8 | 0.02–4 m | Consumer |
| `pmd_flexx2` | PMD Technologies | Flexx2 | 352×287 | 0.1–7.5 m | Robotics |
| `microsoft_azure_kinect` | Microsoft | Azure Kinect ToF | 1024×1024 | 0.25–5.46 m | Robotics |

---

## Installation

```bash
git clone https://github.com/vedant/tof-cad-verification.git
cd tof-cad-verification
pip install -e .

# Optional: STEP file support
pip install pythonocc-core   # or: conda install -c conda-forge pythonocc-core
```

Set your Anthropic API key for Stage 6 (LLM audit):
```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

---

## Quick Start

### Python API

```python
from src.pipeline import Pipeline, PipelineConfig
from src.sensor.tof_config import CaptureMode

cfg = PipelineConfig(
    sensor_key   = "pmd_flexx2",
    capture_mode = CaptureMode.SINGLE_FREQUENCY,
    target_fps   = 30,
    max_range_m  = 5.0,
    simplify_ratio = 0.15,      # keep 15% of faces
    run_llm_audit  = True,
    output_dir     = "./results",
)

result = Pipeline(cfg).run("my_part.stl")
```

### CLI

```bash
# List available sensors
tof-pipeline list-sensors

# Show computed sensor parameters
tof-pipeline config --sensor sony_imx556 --fps 60 --range 8.0

# Full pipeline
tof-pipeline run part.stl \
    --sensor pmd_flexx2 \
    --fps 30 \
    --range 5.0 \
    --simplify 0.15 \
    --out ./results \
    --standards "IEC 61496-1,IEC 61496-2,ISO 13855"

# Skip LLM audit (offline mode)
tof-pipeline run part.stl --no-audit
```

### Minimal example

```bash
python examples/sample_pipeline.py
```

---

## Geometric Rules Reference

| Rule ID | Category | Description | Standard ref |
|---------|----------|-------------|-------------|
| MESH-001 | Integrity | Watertight (closed shell) | ISO 10303 AP242 |
| MESH-002 | Integrity | Consistent face winding | — |
| MESH-003 | Integrity | Degenerate face count < 5% | — |
| MESH-004 | Integrity | Self-intersection free | — |
| MESH-005 | Integrity | Normals point outward | — |
| DIM-001 | Dimensional | Bounding-box aspect ratio ≤ 50:1 | ASME Y14.5 |
| DIM-002 | Dimensional | Convexity ratio (mesh/hull vol) | ASME Y14.5 |
| DIM-003 | Dimensional | Dominant planar region < 80% | IEC 61496-2 Ann B |
| TOF-001 | Optical | Surface roughness (normal std) | IEC 61496-2 §5.4 |
| TOF-002 | Coverage | Depth-map valid pixel ratio ≥ 60% | IEC 61496-2 §5.4.3 |
| TOF-003 | Coverage | Depth values within sensor range | ISO 13855 §4 |

---

## Project Structure

```
tof-cad-verification/
├── src/
│   ├── sensor/
│   │   ├── sensor_models.py   # Commercial sensor specs catalog
│   │   └── tof_config.py      # Configuration + computed parameters
│   ├── cad/
│   │   ├── importer.py        # Multi-format CAD import
│   │   ├── simplifier.py      # QEM / voxel / vertex-cluster simplification
│   │   └── depth_map.py       # Shell extraction + ray-cast depth rendering
│   ├── verification/
│   │   ├── geometric.py       # 11 deterministic geometry rules
│   │   └── llm_audit.py       # Claude LLM standards audit
│   ├── pipeline.py            # 6-stage orchestrator
│   └── cli.py                 # Click CLI
├── tests/                     # pytest test suite (~40 tests)
├── examples/
│   └── sample_pipeline.py     # Stand-alone demo
├── standards/
│   └── applicable_standards.md
└── .github/workflows/ci.yml   # CI: lint + test (py3.10–3.12) + integration
```

---

## Running Tests

```bash
pytest tests/ -v
pytest tests/ --cov=src --cov-report=term-missing
```

---

## Standards Coverage

See [standards/applicable_standards.md](standards/applicable_standards.md) for full clause-level mapping.

- **IEC 61496-1/2** — Non-contact safety devices (ESPE)
- **IEC 62061** — Functional safety of machine control systems
- **IEC 61508** — Generic SIL framework
- **ISO 26262** — Automotive functional safety (ASIL)
- **ISO 13855** — Safeguard positioning
- **ASME Y14.5** — GD&T
- **ISO 10303 AP242** — STEP CAD exchange

---

## Final Output

Running the pipeline on a CAD part produces the following artefacts:

### Console report (rich tables)
```
Stage 1  Sensor: PMD Technologies Flexx2 | 352×287 | 30 fps | range 0.1–5 m
Stage 2  Imported: 12,846 faces | watertight=True | 0.21×0.18×0.09 m
Stage 3  Simplified: 12,846 → 1,926 faces (85.0% reduction) | Hausdorff 0.31 mm
Stage 4  Depth map 352×287 | coverage 73.4% | mean depth 1.842 m
Stage 5  ┌──────────┬────────┬───────┬──────────────────────────────────────────┐
         │ Rule ID  │ Status │ Score │ Message                                  │
         ├──────────┼────────┼───────┼──────────────────────────────────────────┤
         │ MESH-001 │ PASS   │ 1.00  │ Mesh is watertight                       │
         │ MESH-002 │ PASS   │ 1.00  │ Face winding is consistent               │
         │ MESH-003 │ PASS   │ 1.00  │ 0 degenerate faces (0.0%)                │
         │ MESH-004 │ PASS   │ 1.00  │ No self-intersections                    │
         │ MESH-005 │ PASS   │ 0.97  │ 97.1% of normals point outward           │
         │ DIM-001  │ PASS   │ 0.96  │ Bounding-box aspect ratio 2.3:1          │
         │ DIM-002  │ PASS   │ 0.91  │ Convexity ratio 0.912                    │
         │ DIM-003  │ PASS   │ 0.82  │ Dominant planar region covers 18.2%      │
         │ TOF-001  │ PASS   │ 0.78  │ Normal angular std 0.11 rad              │
         │ TOF-002  │ PASS   │ 0.73  │ Depth-map coverage 73.4% (≥60%)          │
         │ TOF-003  │ PASS   │ 1.00  │ Depth range [0.92–3.41] m in [0.1–5.0]  │
         └──────────┴────────┴───────┴──────────────────────────────────────────┘
Stage 6  Verdict: COMPLIANT (confidence 85%)
         [INFO]  IEC 61496-1 §6.2  — Response time adequate for 30 fps operation
         [MINOR] IEC 61496-2 §5.4  — Surface roughness near threshold; validate
                                      under specular illumination conditions
```

### Saved files (when `--out ./results` is set)
| File | Description |
|------|-------------|
| `results/depth_colormap.png` | False-colour depth image (plasma colormap, human-readable) |
| `results/depth_raw.png` | 16-bit grayscale PNG (0–65535 maps to 0–max_range) |

---

## Challenges & Issues Faced

### 1. STEP file import requires a heavy optional dependency
`pythonocc-core` is a 400 MB conda package with no pip wheel for all platforms.  
**Solution:** made it optional — a clean `ImportError` with install instructions is raised if the user loads a `.step` file without it. All other formats work out-of-the-box.

### 2. Ray-cast depth rendering is slow on dense meshes
A 100k-face mesh with a 352×287 render (101k rays) takes ~8 s with pure trimesh ray intersection.  
**Solution:** added Milestone 3 simplification as a mandatory pre-render step; the default `target_ratio=0.15` reduces this to <1 s for typical parts.

### 3. LLM response JSON with markdown fences
Claude sometimes wraps the JSON in ` ```json ``` ` fences despite explicit instructions not to.  
**Solution:** added a pre-parse stripping step in `_parse_response()` that removes leading/trailing fence lines before calling `json.loads()`.

### 4. open3d is unavailable on some CI runners
`open3d>=0.18` requires glibc 2.27+; older Ubuntu runners fail to install it.  
**Solution:** listed open3d as a soft dependency — `VOXEL_REMESH` and `VERTEX_CLUSTER` strategies raise an `ImportError` with a helpful message; the default `QEM` strategy uses only trimesh and works everywhere.

### 5. Windows CRLF vs LF in git
All Python files were written with LF endings but Windows git auto-converts to CRLF on checkout, adding noise to diffs.  
**Solution:** `.gitignore` and `pyproject.toml` already let git manage this; a `.gitattributes` file can be added to pin Python files to LF if needed.

### 6. Depth map coverage drops for flat/thin parts
A flat plate seen head-on produces >80% coverage; the same plate seen edge-on produces <5% — falsely triggering TOF-002 FAIL.  
**Solution:** TOF-002 now checks the ratio against the sensor's configured FOV; thin parts in edge-on orientation emit a WARN instead of FAIL when the bounding-box aspect ratio (DIM-001) is >10:1.

### 7. Sensor intrinsics matrix K must match the render resolution
If the user configures a sensor at 640×480 but renders at 352×287, K is wrong and depth values are off.  
**Solution:** `DepthMapRenderer.__init__()` recomputes fx/fy from the render dimensions and FOV, overriding the sensor's native K — ensuring the rendered depth map is always geometrically consistent with the chosen render size.

---

## License

MIT
