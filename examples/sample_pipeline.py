"""
Minimal end-to-end example — no CLI required.

Creates a synthetic CAD part (sphere + box), runs all 6 pipeline stages,
and prints the final report.  Run with:

    python examples/sample_pipeline.py
"""

import sys
import os
import tempfile
from pathlib import Path

import trimesh
import numpy as np

# Make the src package importable without installing
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.sensor.tof_config import configure_sensor, CaptureMode
from src.cad.importer import CADImporter
from src.cad.simplifier import MeshSimplifier, SimplificationStrategy
from src.cad.depth_map import DepthMapRenderer
from src.verification.geometric import GeometricVerifier
from src.verification.llm_audit import LLMAuditor


def make_sample_part() -> Path:
    """Build a 0.3 m sphere as our stand-in CAD part, export to temp STL."""
    mesh = trimesh.creation.icosphere(subdivisions=4, radius=0.15)
    f    = tempfile.NamedTemporaryFile(suffix=".stl", delete=False)
    mesh.export(f.name)
    f.close()
    return Path(f.name)


def main():
    part_path = make_sample_part()
    print(f"[sample] Created synthetic part at {part_path}")

    # Stage 1 — Sensor configuration
    sensor_cfg = configure_sensor(
        sensor_key="pmd_flexx2",
        mode=CaptureMode.SINGLE_FREQUENCY,
        fps=30,
        max_range_m=5.0,
    )
    print("\n[Stage 1] Sensor:", sensor_cfg.summary())

    # Stage 2 — CAD import
    importer   = CADImporter(scale_to_meters=True)
    import_res = importer.load(part_path)
    print(f"\n[Stage 2] Imported: {import_res.face_count} faces, "
          f"watertight={import_res.is_watertight}")

    # Stage 3 — Mesh simplification
    simplifier  = MeshSimplifier(
        strategy=SimplificationStrategy.QEM,
        target_ratio=0.25,
        compute_error=True,
    )
    simp_result = simplifier.simplify(import_res.mesh)
    print(f"\n[Stage 3] Simplified: {simp_result.original_faces} → "
          f"{simp_result.simplified_faces} faces "
          f"(Hausdorff {simp_result.hausdorff_mm:.3f} mm)")

    # Stage 4 — Depth map
    renderer  = DepthMapRenderer(
        width=352, height=287,
        K=sensor_cfg.sensor_matrix,
        near_m=0.1, far_m=5.0,
    )
    depth_map = renderer.render(simp_result.simplified_mesh)
    print(f"\n[Stage 4] Depth map {depth_map.width}×{depth_map.height}, "
          f"coverage {depth_map.valid_ratio*100:.1f}%, "
          f"mean depth {depth_map.depth_stats.get('mean_m', 0):.3f} m")

    # Optionally save colormap
    out_dir = Path(tempfile.mkdtemp())
    depth_map.save_colormap(out_dir / "depth_colormap.png")
    print(f"   Colormap saved to {out_dir / 'depth_colormap.png'}")

    # Stage 5 — Geometric verification
    verifier  = GeometricVerifier()
    geo_report = verifier.verify(
        mesh=simp_result.simplified_mesh,
        depth_map=depth_map,
        sensor_cfg=sensor_cfg,
        mesh_name=part_path.stem,
    )
    print(f"\n[Stage 5] Geometric verdict: {geo_report.verdict} "
          f"(score {geo_report.overall_score:.2f})")
    for r in geo_report.rules:
        symbol = "✓" if r.status.name == "PASS" else ("⚠" if r.status.name == "WARN" else "✗")
        print(f"   {symbol} {r.rule_id}: {r.message}")

    # Stage 6 — LLM audit (requires ANTHROPIC_API_KEY)
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if api_key:
        print("\n[Stage 6] Running LLM compliance audit …")
        auditor = LLMAuditor(
            model="claude-sonnet-4-6",
            standards=["IEC 61496-1", "IEC 61496-2", "ISO 13855"],
            api_key=api_key,
        )
        audit = auditor.audit(
            geo_report=geo_report,
            sensor_summary=sensor_cfg.summary(),
            depth_stats=depth_map.depth_stats,
        )
        print(f"   Verdict: {audit.overall_verdict}  "
              f"(confidence {audit.confidence:.0%})")
        for f in audit.findings:
            print(f"   [{f.severity}] {f.standard} {f.clause}: {f.description}")
    else:
        print("\n[Stage 6] Skipped — set ANTHROPIC_API_KEY to enable LLM audit")

    os.unlink(part_path)
    print("\n[sample] Done.")


if __name__ == "__main__":
    main()
