"""
Milestone 3 — CAD model complexity reduction.

Three strategies are provided, ordered by fidelity/speed tradeoff:
  1. Quadric Error Metric (QEM) decimation — via trimesh (best fidelity)
  2. Voxel-based remeshing           — via open3d (uniform sampling)
  3. Vertex clustering               — fast, low memory (large scenes)

A target complexity can be expressed as either:
  • an absolute face count  (faces=N)
  • a reduction ratio       (ratio=0.1  → keep 10 % of faces)
  • a max-edge-length limit (max_edge_m=0.005 → 5 mm edges)
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional

import numpy as np
import trimesh

try:
    import open3d as o3d
    _HAS_O3D = True
except ImportError:
    _HAS_O3D = False


# ---------------------------------------------------------------------------
# Strategy enum
# ---------------------------------------------------------------------------

class SimplificationStrategy(Enum):
    QEM           = auto()   # Quadric Error Metric — highest fidelity
    VOXEL_REMESH  = auto()   # Voxel-based  (requires open3d)
    VERTEX_CLUSTER = auto()  # Vertex clustering (requires open3d)


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

@dataclass
class SimplificationResult:
    original_mesh:    trimesh.Trimesh
    simplified_mesh:  trimesh.Trimesh
    strategy:         SimplificationStrategy
    elapsed_s:        float

    original_faces:   int  = field(init=False)
    simplified_faces: int  = field(init=False)
    reduction_ratio:  float = field(init=False)
    hausdorff_mm:     Optional[float] = None   # filled in if compute_error=True

    def __post_init__(self) -> None:
        self.original_faces   = len(self.original_mesh.faces)
        self.simplified_faces = len(self.simplified_mesh.faces)
        self.reduction_ratio  = (
            1.0 - self.simplified_faces / max(self.original_faces, 1)
        )

    def summary(self) -> dict:
        return {
            "strategy":         self.strategy.name,
            "original_faces":   self.original_faces,
            "simplified_faces": self.simplified_faces,
            "reduction_pct":    round(self.reduction_ratio * 100, 1),
            "hausdorff_mm":     round(self.hausdorff_mm, 4) if self.hausdorff_mm else None,
            "elapsed_s":        round(self.elapsed_s, 3),
        }


# ---------------------------------------------------------------------------
# Simplifier
# ---------------------------------------------------------------------------

class MeshSimplifier:
    """
    Reduce the polygon count of a CAD mesh while preserving geometric fidelity.

    Parameters
    ----------
    strategy          : simplification algorithm to use
    target_faces      : desired face count (takes precedence over ratio)
    target_ratio      : fraction of faces to keep (0 < ratio ≤ 1)
    max_edge_length_m : voxel/cluster cell size (used by VOXEL_REMESH,
                        VERTEX_CLUSTER); ignored by QEM
    compute_error     : if True, compute Hausdorff distance in mm after
                        simplification (slower but informative)
    """

    def __init__(
        self,
        strategy: SimplificationStrategy = SimplificationStrategy.QEM,
        target_faces: Optional[int]       = None,
        target_ratio: float               = 0.1,
        max_edge_length_m: float          = 0.005,
        compute_error: bool               = False,
    ) -> None:
        if not (0 < target_ratio <= 1):
            raise ValueError("target_ratio must be in (0, 1]")
        self.strategy          = strategy
        self.target_faces      = target_faces
        self.target_ratio      = target_ratio
        self.max_edge_length_m = max_edge_length_m
        self.compute_error     = compute_error

    # ------------------------------------------------------------------
    def simplify(self, mesh: trimesh.Trimesh) -> SimplificationResult:
        n_faces      = len(mesh.faces)
        target       = self.target_faces or max(4, int(n_faces * self.target_ratio))

        t0 = time.perf_counter()
        result_mesh = self._dispatch(mesh, target)
        elapsed     = time.perf_counter() - t0

        result = SimplificationResult(
            original_mesh=mesh,
            simplified_mesh=result_mesh,
            strategy=self.strategy,
            elapsed_s=elapsed,
        )

        if self.compute_error:
            result.hausdorff_mm = _hausdorff_distance_mm(mesh, result_mesh)

        return result

    # ------------------------------------------------------------------
    def _dispatch(
        self, mesh: trimesh.Trimesh, target: int
    ) -> trimesh.Trimesh:
        if self.strategy == SimplificationStrategy.QEM:
            return self._qem(mesh, target)
        elif self.strategy == SimplificationStrategy.VOXEL_REMESH:
            return self._voxel_remesh(mesh)
        elif self.strategy == SimplificationStrategy.VERTEX_CLUSTER:
            return self._vertex_cluster(mesh)
        raise ValueError(f"Unknown strategy: {self.strategy}")

    # ------------------------------------------------------------------
    # QEM via trimesh
    # ------------------------------------------------------------------
    def _qem(self, mesh: trimesh.Trimesh, target: int) -> trimesh.Trimesh:
        simplified = mesh.simplify_quadric_decimation(face_count=target)
        return simplified

    # ------------------------------------------------------------------
    # Voxel remesh via open3d
    # ------------------------------------------------------------------
    def _voxel_remesh(self, mesh: trimesh.Trimesh) -> trimesh.Trimesh:
        _require_o3d("VOXEL_REMESH")
        o3d_mesh = _to_o3d(mesh)
        o3d_mesh = o3d_mesh.simplify_vertex_clustering(
            voxel_size=self.max_edge_length_m,
            contraction=o3d.geometry.SimplificationContraction.Average,
        )
        return _from_o3d(o3d_mesh)

    # ------------------------------------------------------------------
    # Vertex clustering via open3d
    # ------------------------------------------------------------------
    def _vertex_cluster(self, mesh: trimesh.Trimesh) -> trimesh.Trimesh:
        _require_o3d("VERTEX_CLUSTER")
        o3d_mesh = _to_o3d(mesh)
        o3d_mesh = o3d_mesh.simplify_vertex_clustering(
            voxel_size=self.max_edge_length_m * 2,
            contraction=o3d.geometry.SimplificationContraction.Quadric,
        )
        return _from_o3d(o3d_mesh)


# ---------------------------------------------------------------------------
# Conversion helpers
# ---------------------------------------------------------------------------

def _to_o3d(mesh: trimesh.Trimesh):
    o3d_mesh = o3d.geometry.TriangleMesh()
    o3d_mesh.vertices  = o3d.utility.Vector3dVector(mesh.vertices.astype(np.float64))
    o3d_mesh.triangles = o3d.utility.Vector3iVector(mesh.faces.astype(np.int32))
    o3d_mesh.compute_vertex_normals()
    return o3d_mesh


def _from_o3d(o3d_mesh) -> trimesh.Trimesh:
    verts = np.asarray(o3d_mesh.vertices)
    faces = np.asarray(o3d_mesh.triangles)
    return trimesh.Trimesh(vertices=verts, faces=faces, process=True)


def _require_o3d(strat: str) -> None:
    if not _HAS_O3D:
        raise ImportError(
            f"Strategy {strat} requires open3d: pip install open3d"
        )


# ---------------------------------------------------------------------------
# Hausdorff distance
# ---------------------------------------------------------------------------

def _hausdorff_distance_mm(
    mesh_a: trimesh.Trimesh,
    mesh_b: trimesh.Trimesh,
    n_samples: int = 5_000,
) -> float:
    """
    Approximate one-sided Hausdorff distance from A→B in millimetres.
    Uses random surface sampling for speed.
    """
    pts_a, _   = trimesh.sample.sample_surface(mesh_a, n_samples)
    pts_b, _   = trimesh.sample.sample_surface(mesh_b, n_samples)
    from scipy.spatial import cKDTree
    tree   = cKDTree(pts_b)
    dists, _ = tree.query(pts_a, k=1, workers=-1)
    return float(dists.max()) * 1000.0   # m → mm
