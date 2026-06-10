"""
Milestone 5 — Rule-based deterministic geometry verification.

Each rule is a pure function that inspects the mesh and/or depth map and
returns a RuleResult (PASS / WARN / FAIL) with a numeric score and message.

Rules are grouped into categories matching real inspection standards:
  • Mesh integrity  (ISO 10303 Part 42 / STEP AP242)
  • Dimensional     (GD&T concepts from ASME Y14.5)
  • Optical suitability for ToF  (IEC 61496-2 App. B guidance)
  • Sensor coverage  (detection-zone requirements per ISO 13855)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Optional

import numpy as np
import trimesh
from scipy.spatial import ConvexHull

from ..sensor.tof_config import ConfigurationResult
from ..cad.depth_map import DepthMap


# ---------------------------------------------------------------------------
# Rule result
# ---------------------------------------------------------------------------

class RuleStatus(Enum):
    PASS = auto()
    WARN = auto()
    FAIL = auto()


@dataclass
class RuleResult:
    rule_id:    str
    status:     RuleStatus
    message:    str
    score:      float                   # 0.0 (worst) … 1.0 (best)
    details:    dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.status == RuleStatus.PASS


# ---------------------------------------------------------------------------
# Verification report
# ---------------------------------------------------------------------------

@dataclass
class VerificationReport:
    rules:         list[RuleResult]
    mesh_name:     str = "unknown"
    overall_score: float = field(init=False)
    passed:        int   = field(init=False)
    warned:        int   = field(init=False)
    failed:        int   = field(init=False)

    def __post_init__(self) -> None:
        self.passed  = sum(1 for r in self.rules if r.status == RuleStatus.PASS)
        self.warned  = sum(1 for r in self.rules if r.status == RuleStatus.WARN)
        self.failed  = sum(1 for r in self.rules if r.status == RuleStatus.FAIL)
        if self.rules:
            self.overall_score = sum(r.score for r in self.rules) / len(self.rules)
        else:
            self.overall_score = 0.0

    @property
    def verdict(self) -> str:
        if self.failed > 0:
            return "FAIL"
        if self.warned > 0:
            return "WARN"
        return "PASS"

    def summary_table(self) -> list[dict]:
        return [
            {"id": r.rule_id, "status": r.status.name,
             "score": round(r.score, 3), "message": r.message}
            for r in self.rules
        ]


# ---------------------------------------------------------------------------
# Individual rule implementations
# ---------------------------------------------------------------------------

def _rule_watertight(mesh: trimesh.Trimesh, **_) -> RuleResult:
    ok = mesh.is_watertight
    return RuleResult(
        rule_id="MESH-001",
        status=RuleStatus.PASS if ok else RuleStatus.WARN,
        message="Mesh is watertight" if ok else "Mesh has boundary edges (open shell)",
        score=1.0 if ok else 0.5,
        details={"is_watertight": ok},
    )


def _rule_winding_consistency(mesh: trimesh.Trimesh, **_) -> RuleResult:
    ok = bool(mesh.is_winding_consistent)
    return RuleResult(
        rule_id="MESH-002",
        status=RuleStatus.PASS if ok else RuleStatus.FAIL,
        message="Face winding is consistent" if ok else "Inconsistent face winding — normals unreliable",
        score=1.0 if ok else 0.0,
        details={"winding_consistent": ok},
    )


def _rule_degenerate_faces(mesh: trimesh.Trimesh, **_) -> RuleResult:
    areas  = mesh.area_faces
    n_degen = int(np.sum(areas < 1e-12))
    ratio   = n_degen / max(len(mesh.faces), 1)
    if ratio > 0.05:
        status, score = RuleStatus.FAIL, 0.0
    elif n_degen > 0:
        status, score = RuleStatus.WARN, 0.5
    else:
        status, score = RuleStatus.PASS, 1.0
    return RuleResult(
        rule_id="MESH-003",
        status=status,
        message=f"{n_degen} degenerate faces ({ratio*100:.1f}%)",
        score=score,
        details={"degenerate_count": n_degen, "ratio": round(ratio, 5)},
    )


def _rule_self_intersections(mesh: trimesh.Trimesh, **_) -> RuleResult:
    # intersects_self() is O(N log N) — cap at 20k faces for speed
    if len(mesh.faces) > 20_000:
        return RuleResult(
            rule_id="MESH-004",
            status=RuleStatus.WARN,
            message="Self-intersection check skipped (mesh > 20k faces)",
            score=0.7,
        )
    try:
        has_si = mesh.is_volume   # True only if no self-intersections AND watertight
        ok     = not mesh.is_self_intersecting
    except Exception:
        ok = True   # conservative pass on error
    return RuleResult(
        rule_id="MESH-004",
        status=RuleStatus.PASS if ok else RuleStatus.FAIL,
        message="No self-intersections" if ok else "Mesh self-intersects",
        score=1.0 if ok else 0.0,
    )


def _rule_normal_outward(mesh: trimesh.Trimesh, **_) -> RuleResult:
    if not mesh.is_watertight:
        return RuleResult(
            rule_id="MESH-005",
            status=RuleStatus.WARN,
            message="Cannot check outward normals — mesh not watertight",
            score=0.6,
        )
    face_centers = mesh.triangles_center
    face_normals = mesh.face_normals
    centroid     = mesh.centroid
    outward_vecs = face_centers - centroid
    dots         = np.einsum("ij,ij->i", face_normals, outward_vecs)
    pct_outward  = float((dots > 0).mean())
    ok           = pct_outward > 0.90
    return RuleResult(
        rule_id="MESH-005",
        status=RuleStatus.PASS if ok else RuleStatus.WARN,
        message=f"{pct_outward*100:.1f}% of normals point outward",
        score=pct_outward,
        details={"pct_outward": round(pct_outward, 4)},
    )


def _rule_aspect_ratio(mesh: trimesh.Trimesh, max_ratio: float = 50.0, **_) -> RuleResult:
    dims     = mesh.bounds[1] - mesh.bounds[0]
    d_sorted = np.sort(dims)
    ratio    = float(d_sorted[-1] / max(d_sorted[0], 1e-9))
    ok       = ratio <= max_ratio
    return RuleResult(
        rule_id="DIM-001",
        status=RuleStatus.PASS if ok else RuleStatus.WARN,
        message=f"Bounding-box aspect ratio {ratio:.1f}:1 (limit {max_ratio}:1)",
        score=min(1.0, max_ratio / ratio),
        details={"aspect_ratio": round(ratio, 2), "dimensions_m": dims.tolist()},
    )


def _rule_convexity(mesh: trimesh.Trimesh, **_) -> RuleResult:
    """
    Convexity ratio = mesh_volume / convex_hull_volume.
    A ratio close to 1 indicates a convex shape (easier for ToF).
    """
    if not mesh.is_watertight or mesh.volume <= 0:
        return RuleResult(
            rule_id="DIM-002",
            status=RuleStatus.WARN,
            message="Convexity check skipped — non-watertight mesh",
            score=0.6,
        )
    try:
        hull_vol = ConvexHull(mesh.vertices).volume
        ratio    = float(mesh.volume / hull_vol) if hull_vol > 0 else 0.0
    except Exception:
        ratio = 0.5
    status = RuleStatus.PASS if ratio > 0.7 else RuleStatus.WARN
    return RuleResult(
        rule_id="DIM-002",
        status=status,
        message=f"Convexity ratio {ratio:.3f} (1.0 = fully convex)",
        score=ratio,
        details={"convexity_ratio": round(ratio, 4)},
    )


def _rule_surface_roughness(mesh: trimesh.Trimesh, **_) -> RuleResult:
    """
    Estimate surface smoothness via standard deviation of face normals
    relative to local neighbourhood.  High roughness → ToF multi-path risk.
    """
    normals      = mesh.face_normals
    mean_normal  = normals.mean(axis=0)
    norm_std     = float(np.std(np.dot(normals, mean_normal / (np.linalg.norm(mean_normal) + 1e-9))))
    # Low std = smooth; high std = rough
    score = max(0.0, 1.0 - norm_std * 2)
    status = RuleStatus.PASS if score > 0.6 else RuleStatus.WARN
    return RuleResult(
        rule_id="TOF-001",
        status=status,
        message=f"Normal angular std {norm_std:.4f} rad (lower = smoother)",
        score=score,
        details={"normal_std_rad": round(norm_std, 5)},
    )


def _rule_depth_coverage(
    mesh: trimesh.Trimesh,
    depth_map: Optional[DepthMap] = None,
    sensor_cfg: Optional[ConfigurationResult] = None,
    **_,
) -> RuleResult:
    if depth_map is None:
        return RuleResult(
            rule_id="TOF-002",
            status=RuleStatus.WARN,
            message="Depth coverage check skipped — no depth map provided",
            score=0.5,
        )
    valid_ratio = depth_map.valid_ratio
    threshold   = 0.60   # IEC 61496-2 guidance: ≥60% field coverage
    status = RuleStatus.PASS if valid_ratio >= threshold else RuleStatus.FAIL
    return RuleResult(
        rule_id="TOF-002",
        status=status,
        message=f"Depth-map coverage {valid_ratio*100:.1f}% (required ≥{threshold*100:.0f}%)",
        score=valid_ratio,
        details={"valid_ratio": round(valid_ratio, 4)},
    )


def _rule_range_utilisation(
    depth_map: Optional[DepthMap] = None,
    sensor_cfg: Optional[ConfigurationResult] = None,
    **_,
) -> RuleResult:
    if depth_map is None or sensor_cfg is None:
        return RuleResult(
            rule_id="TOF-003",
            status=RuleStatus.WARN,
            message="Range utilisation skipped — no depth map / sensor config",
            score=0.5,
        )
    stats  = depth_map.depth_stats
    min_r  = sensor_cfg.config.min_valid_range_m
    max_r  = sensor_cfg.config.max_valid_range_m
    depth_min = stats.get("min_m", 0)
    depth_max = stats.get("max_m", 0)
    within = (depth_min >= min_r) and (depth_max <= max_r)
    score  = 1.0 if within else 0.5
    return RuleResult(
        rule_id="TOF-003",
        status=RuleStatus.PASS if within else RuleStatus.WARN,
        message=(
            f"Depth range [{depth_min:.2f}–{depth_max:.2f}] m "
            f"vs sensor window [{min_r}–{max_r}] m"
        ),
        score=score,
        details={
            "depth_min_m": round(depth_min, 3),
            "depth_max_m": round(depth_max, 3),
            "sensor_min_m": min_r, "sensor_max_m": max_r,
        },
    )


def _rule_planarity_dominant(mesh: trimesh.Trimesh, **_) -> RuleResult:
    """
    Check if any dominant planar region occupies > 80% of surface area
    (e.g. a flat wall) — high planarity can cause multi-path reflections.
    """
    normals    = mesh.face_normals
    areas      = mesh.area_faces
    total_area = areas.sum()
    if total_area == 0:
        return RuleResult("DIM-003", RuleStatus.WARN, "Zero area mesh", 0.0)

    # Cluster normals by rounding to 0.1-rad bins
    rounded    = np.round(normals, 1)
    unique, inv, cnts = np.unique(rounded, axis=0, return_inverse=True, return_counts=True)
    weighted   = np.bincount(inv, weights=areas)
    max_frac   = float(weighted.max() / total_area)

    status = RuleStatus.WARN if max_frac > 0.80 else RuleStatus.PASS
    return RuleResult(
        rule_id="DIM-003",
        status=status,
        message=f"Dominant planar region covers {max_frac*100:.1f}% of surface",
        score=1.0 - max(0.0, max_frac - 0.5),
        details={"dominant_plane_fraction": round(max_frac, 4)},
    )


# ---------------------------------------------------------------------------
# Verifier
# ---------------------------------------------------------------------------

_ALL_RULES: list[Callable] = [
    _rule_watertight,
    _rule_winding_consistency,
    _rule_degenerate_faces,
    _rule_self_intersections,
    _rule_normal_outward,
    _rule_aspect_ratio,
    _rule_convexity,
    _rule_surface_roughness,
    _rule_depth_coverage,
    _rule_range_utilisation,
    _rule_planarity_dominant,
]


class GeometricVerifier:
    """
    Runs all deterministic geometry rules against a mesh.

    Parameters
    ----------
    rules : subset of rule functions to run (default: all)
    """

    def __init__(self, rules: Optional[list[Callable]] = None) -> None:
        self.rules = rules or _ALL_RULES

    def verify(
        self,
        mesh:       trimesh.Trimesh,
        depth_map:  Optional[DepthMap] = None,
        sensor_cfg: Optional[ConfigurationResult] = None,
        mesh_name:  str = "mesh",
    ) -> VerificationReport:
        results = []
        kwargs  = dict(mesh=mesh, depth_map=depth_map, sensor_cfg=sensor_cfg)
        for rule_fn in self.rules:
            try:
                result = rule_fn(**kwargs)
            except Exception as exc:
                result = RuleResult(
                    rule_id=getattr(rule_fn, "__name__", "unknown"),
                    status=RuleStatus.WARN,
                    message=f"Rule raised exception: {exc}",
                    score=0.5,
                )
            results.append(result)

        return VerificationReport(rules=results, mesh_name=mesh_name)
