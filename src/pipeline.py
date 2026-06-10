"""
Full end-to-end pipeline orchestrator.

Stages (mirrors task milestones):
  1. Sensor configuration
  2. CAD import
  3. Mesh simplification
  4. Depth-map generation
  5. Geometric (rule-based) verification
  6. LLM-based standards audit
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import trimesh
from rich.console import Console
from rich.table import Table
from rich import box

from .sensor.tof_config import ConfigurationResult, configure_sensor, CaptureMode
from .cad.importer import CADImporter
from .cad.simplifier import MeshSimplifier, SimplificationStrategy, SimplificationResult
from .cad.depth_map import DepthMapRenderer, DepthMap
from .verification.geometric import GeometricVerifier, VerificationReport
from .verification.llm_audit import LLMAuditor, AuditReport

console = Console()


# ---------------------------------------------------------------------------
# Pipeline configuration
# ---------------------------------------------------------------------------

@dataclass
class PipelineConfig:
    sensor_key:        str   = "pmd_flexx2"
    capture_mode:      CaptureMode = CaptureMode.SINGLE_FREQUENCY
    target_fps:        int   = 30
    max_range_m:       float = 5.0

    simplify_ratio:    float = 0.15
    simplify_strategy: SimplificationStrategy = SimplificationStrategy.QEM

    render_width:      int   = 352
    render_height:     int   = 287

    run_llm_audit:     bool  = True
    llm_model:         str   = "claude-sonnet-4-6"
    llm_standards:     list  = field(default_factory=lambda: [
        "IEC 61496-1", "IEC 61496-2", "IEC 62061", "ISO 13855",
    ])

    output_dir:        Optional[Path] = None


# ---------------------------------------------------------------------------
# Pipeline result
# ---------------------------------------------------------------------------

@dataclass
class PipelineResult:
    sensor_cfg:       ConfigurationResult
    simplification:   SimplificationResult
    depth_map:        DepthMap
    geo_report:       VerificationReport
    audit_report:     Optional[AuditReport]
    total_time_s:     float
    config:           PipelineConfig


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

class Pipeline:
    """
    Orchestrates the full ToF-CAD verification pipeline.

    Usage::

        pipe   = Pipeline(PipelineConfig(sensor_key="sony_imx556"))
        result = pipe.run("assembly.stl")
        pipe.print_report(result)
    """

    def __init__(self, config: Optional[PipelineConfig] = None) -> None:
        self.config = config or PipelineConfig()

    # ------------------------------------------------------------------
    def run(self, cad_path: str | Path) -> PipelineResult:
        cfg = self.config
        t_total = time.perf_counter()

        # ── Stage 1: Sensor configuration ─────────────────────────────
        console.rule("[bold blue]Stage 1 — Sensor Configuration")
        sensor_cfg = configure_sensor(
            sensor_key=cfg.sensor_key,
            mode=cfg.capture_mode,
            fps=cfg.target_fps,
            max_range_m=cfg.max_range_m,
        )
        console.print_json(json.dumps(sensor_cfg.summary()))

        # ── Stage 2: CAD import ────────────────────────────────────────
        console.rule("[bold blue]Stage 2 — CAD Import")
        importer    = CADImporter(scale_to_meters=True, fix_normals=True)
        import_res  = importer.load(cad_path)
        console.print_json(json.dumps(import_res.summary()))
        mesh        = import_res.mesh

        # ── Stage 3: Mesh simplification ──────────────────────────────
        console.rule("[bold blue]Stage 3 — Mesh Simplification")
        simplifier  = MeshSimplifier(
            strategy=cfg.simplify_strategy,
            target_ratio=cfg.simplify_ratio,
            compute_error=True,
        )
        simp_result = simplifier.simplify(mesh)
        console.print_json(json.dumps(simp_result.summary()))
        simple_mesh = simp_result.simplified_mesh

        # ── Stage 4: Depth-map generation ─────────────────────────────
        console.rule("[bold blue]Stage 4 — Depth-Map Generation")
        renderer = DepthMapRenderer(
            width=cfg.render_width,
            height=cfg.render_height,
            K=sensor_cfg.sensor_matrix,
            near_m=cfg.max_range_m * 0.05,
            far_m=cfg.max_range_m,
        )
        depth_map = renderer.render(simple_mesh)
        console.print_json(json.dumps({
            "resolution":   f"{depth_map.width}×{depth_map.height}",
            "render_time_s": round(depth_map.render_time_s, 3),
            **depth_map.depth_stats,
        }))

        if cfg.output_dir:
            out = Path(cfg.output_dir)
            out.mkdir(parents=True, exist_ok=True)
            depth_map.save_colormap(out / "depth_colormap.png")
            depth_map.save_png(out / "depth_raw.png")
            console.print(f"[green]Depth maps saved to {out}")

        # ── Stage 5: Geometric verification ───────────────────────────
        console.rule("[bold blue]Stage 5 — Geometric Verification")
        verifier   = GeometricVerifier()
        geo_report = verifier.verify(
            mesh=simple_mesh,
            depth_map=depth_map,
            sensor_cfg=sensor_cfg,
            mesh_name=Path(cad_path).stem,
        )
        _print_geo_report(geo_report)

        # ── Stage 6: LLM audit ────────────────────────────────────────
        audit_report = None
        if cfg.run_llm_audit:
            console.rule("[bold blue]Stage 6 — LLM Standards Audit")
            try:
                auditor = LLMAuditor(
                    model=cfg.llm_model,
                    standards=cfg.llm_standards,
                )
                audit_report = auditor.audit(
                    geo_report=geo_report,
                    sensor_summary=sensor_cfg.summary(),
                    depth_stats=depth_map.depth_stats,
                    mesh_meta=import_res.summary(),
                )
                console.print_json(json.dumps(audit_report.summary()))
                _print_audit_report(audit_report)
            except Exception as exc:
                console.print(f"[red]LLM audit failed: {exc}")

        total_time = time.perf_counter() - t_total
        console.rule(f"[bold green]Pipeline complete in {total_time:.2f} s")

        return PipelineResult(
            sensor_cfg=sensor_cfg,
            simplification=simp_result,
            depth_map=depth_map,
            geo_report=geo_report,
            audit_report=audit_report,
            total_time_s=total_time,
            config=cfg,
        )

    # ------------------------------------------------------------------
    def print_report(self, result: PipelineResult) -> None:
        console.rule("[bold]Final Report")
        geo = result.geo_report
        console.print(
            f"Geometry: [bold {'green' if geo.verdict == 'PASS' else 'red'}]{geo.verdict}[/]  "
            f"(score {geo.overall_score:.2f}, "
            f"{geo.passed}✓ {geo.warned}⚠ {geo.failed}✗)"
        )
        if result.audit_report:
            ar = result.audit_report
            colour = {"COMPLIANT": "green", "NON_COMPLIANT": "red"}.get(ar.overall_verdict, "yellow")
            console.print(
                f"Compliance: [bold {colour}]{ar.overall_verdict}[/]  "
                f"(confidence {ar.confidence:.0%}, "
                f"{ar.critical_count} critical, {ar.major_count} major)"
            )


# ---------------------------------------------------------------------------
# Pretty-print helpers
# ---------------------------------------------------------------------------

def _print_geo_report(report: VerificationReport) -> None:
    t = Table(title="Geometric Rules", box=box.ROUNDED)
    t.add_column("Rule ID", style="cyan")
    t.add_column("Status")
    t.add_column("Score", justify="right")
    t.add_column("Message")
    for r in report.rules:
        colour = {"PASS": "green", "WARN": "yellow", "FAIL": "red"}[r.status.name]
        t.add_row(r.rule_id, f"[{colour}]{r.status.name}[/]", f"{r.score:.2f}", r.message)
    console.print(t)


def _print_audit_report(report: AuditReport) -> None:
    t = Table(title="LLM Audit Findings", box=box.ROUNDED)
    t.add_column("Standard",   style="cyan")
    t.add_column("Clause",     style="dim")
    t.add_column("Severity")
    t.add_column("Description")
    for f in report.findings:
        colour = {
            "CRITICAL": "red bold", "MAJOR": "red",
            "MINOR": "yellow", "INFO": "green",
        }.get(f.severity, "white")
        t.add_row(f.standard, f.clause, f"[{colour}]{f.severity}[/]", f.description[:80])
    console.print(t)
