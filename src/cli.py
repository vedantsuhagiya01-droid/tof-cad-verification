"""
CLI entry-point: tof-pipeline

Examples
--------
  tof-pipeline run part.stl --sensor sony_imx556 --out ./results
  tof-pipeline list-sensors
  tof-pipeline config --sensor pmd_flexx2 --fps 60 --range 4.0
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.table import Table
from rich import box

console = Console()


@click.group()
def main():
    """ToF-CAD Verification Pipeline — 3D sensor + CAD compliance tool."""
    pass


# ---------------------------------------------------------------------------
# list-sensors
# ---------------------------------------------------------------------------

@main.command("list-sensors")
def list_sensors():
    """Print the commercial ToF sensor catalog."""
    from src.sensor.sensor_models import SENSOR_CATALOG
    t = Table(title="Commercial ToF Sensor Catalog", box=box.ROUNDED)
    t.add_column("Key",          style="cyan", no_wrap=True)
    t.add_column("Manufacturer", style="dim")
    t.add_column("Model")
    t.add_column("Resolution")
    t.add_column("Range (m)")
    t.add_column("FPS")
    t.add_column("Domain")
    for key, spec in SENSOR_CATALOG.items():
        t.add_row(
            key,
            spec.manufacturer[:20],
            spec.model,
            f"{spec.resolution_h}×{spec.resolution_v}",
            f"{spec.min_range_m}–{spec.max_range_m}",
            str(spec.max_fps),
            spec.application_domain,
        )
    console.print(t)


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@main.command("config")
@click.option("--sensor",  default="pmd_flexx2", show_default=True)
@click.option("--fps",     default=30,           show_default=True, type=int)
@click.option("--range",   "max_range", default=5.0, show_default=True, type=float)
@click.option("--mode",    default="SINGLE_FREQUENCY", show_default=True,
              type=click.Choice(["SINGLE_FREQUENCY", "DUAL_FREQUENCY", "HDR", "BINNING_2X2"]))
def config_cmd(sensor, fps, max_range, mode):
    """Display computed sensor configuration parameters."""
    from src.sensor.tof_config import configure_sensor, CaptureMode
    result = configure_sensor(
        sensor_key=sensor,
        mode=CaptureMode[mode],
        fps=fps,
        max_range_m=max_range,
    )
    console.print_json(json.dumps(result.summary(), indent=2))


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------

@main.command("run")
@click.argument("cad_file", type=click.Path(exists=True))
@click.option("--sensor",    default="pmd_flexx2",       show_default=True)
@click.option("--fps",       default=30,                 show_default=True, type=int)
@click.option("--range",     "max_range", default=5.0,   show_default=True, type=float)
@click.option("--simplify",  default=0.15,               show_default=True, type=float,
              help="Face reduction ratio (0.15 = keep 15%)")
@click.option("--out",       default=None,               help="Output directory for depth maps")
@click.option("--no-audit",  is_flag=True, default=False, help="Skip LLM audit stage")
@click.option("--standards", default="IEC 61496-1,IEC 61496-2,IEC 62061,ISO 13855",
              help="Comma-separated standards to audit against")
def run_cmd(cad_file, sensor, fps, max_range, simplify, out, no_audit, standards):
    """Run the full 6-stage ToF-CAD verification pipeline on CAD_FILE."""
    from src.pipeline import Pipeline, PipelineConfig
    from src.cad.simplifier import SimplificationStrategy
    from src.sensor.tof_config import CaptureMode

    std_list = [s.strip() for s in standards.split(",")]
    cfg = PipelineConfig(
        sensor_key=sensor,
        target_fps=fps,
        max_range_m=max_range,
        simplify_ratio=simplify,
        simplify_strategy=SimplificationStrategy.QEM,
        run_llm_audit=not no_audit,
        llm_standards=std_list,
        output_dir=Path(out) if out else None,
    )
    pipe   = Pipeline(cfg)
    result = pipe.run(cad_file)
    pipe.print_report(result)


if __name__ == "__main__":
    main()
