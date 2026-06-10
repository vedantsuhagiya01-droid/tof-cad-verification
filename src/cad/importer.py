"""
Milestone 2 — CAD import interface.

Supports: STL (binary + ASCII), OBJ, PLY, GLTF/GLB, OFF, 3MF, and STEP
(when pythonocc-core is installed).  Every format is normalised into a
trimesh.Trimesh so downstream stages have a single contract.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import trimesh

try:
    from OCC.Core.STEPControl import STEPControl_Reader
    from OCC.Core.IFSelect import IFSelect_RetDone
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.TopoDS import TopoDS_Shape
    _HAS_OCC = True
except ImportError:
    _HAS_OCC = False


# ---------------------------------------------------------------------------
# Supported extensions
# ---------------------------------------------------------------------------

NATIVE_EXTENSIONS = {
    ".stl", ".obj", ".ply", ".gltf", ".glb", ".off", ".3mf", ".dae",
}
STEP_EXTENSIONS = {".step", ".stp"}
ALL_SUPPORTED   = NATIVE_EXTENSIONS | STEP_EXTENSIONS


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass
class ImportResult:
    """Holds the imported mesh plus provenance metadata."""

    mesh:         trimesh.Trimesh
    source_path:  Path
    format:       str
    import_time_s: float

    # Derived geometry stats
    vertex_count:  int   = field(init=False)
    face_count:    int   = field(init=False)
    is_watertight: bool  = field(init=False)
    is_winding_consistent: bool = field(init=False)
    bounding_box_m: np.ndarray  = field(init=False)   # shape (2, 3): [min, max]
    surface_area_m2: float      = field(init=False)
    volume_m3:       Optional[float] = field(default=None, init=False)
    sha256:          str   = field(init=False)

    def __post_init__(self) -> None:
        m = self.mesh
        self.vertex_count  = len(m.vertices)
        self.face_count    = len(m.faces)
        self.is_watertight = m.is_watertight
        self.is_winding_consistent = bool(m.is_winding_consistent)
        self.bounding_box_m = np.array([m.bounds[0], m.bounds[1]])
        self.surface_area_m2 = float(m.area)
        if m.is_watertight:
            self.volume_m3 = float(m.volume)

        raw = self.source_path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()

    @property
    def dimensions_m(self) -> np.ndarray:
        return self.bounding_box_m[1] - self.bounding_box_m[0]

    def summary(self) -> dict:
        return {
            "source":       str(self.source_path),
            "format":       self.format,
            "vertices":     self.vertex_count,
            "faces":        self.face_count,
            "watertight":   self.is_watertight,
            "winding_ok":   self.is_winding_consistent,
            "dimensions_m": self.dimensions_m.tolist(),
            "surface_area_m2": round(self.surface_area_m2, 6),
            "volume_m3":    round(self.volume_m3, 9) if self.volume_m3 else None,
            "import_time_s": round(self.import_time_s, 4),
            "sha256":        self.sha256[:16] + "…",
        }


# ---------------------------------------------------------------------------
# Importer
# ---------------------------------------------------------------------------

class CADImporter:
    """
    Multi-format CAD import interface.

    Usage::

        importer = CADImporter(scale_to_meters=True)
        result   = importer.load("part.step")
    """

    def __init__(
        self,
        scale_to_meters: bool = True,
        merge_vertices: bool  = True,
        fix_normals: bool     = True,
        auto_center: bool     = False,
    ) -> None:
        self.scale_to_meters = scale_to_meters
        self.merge_vertices  = merge_vertices
        self.fix_normals     = fix_normals
        self.auto_center     = auto_center

    # ------------------------------------------------------------------
    def load(self, path: str | Path) -> ImportResult:
        path   = Path(path)
        suffix = path.suffix.lower()

        if not path.exists():
            raise FileNotFoundError(f"CAD file not found: {path}")
        if suffix not in ALL_SUPPORTED:
            raise ValueError(
                f"Unsupported format '{suffix}'. "
                f"Supported: {sorted(ALL_SUPPORTED)}"
            )

        t0 = time.perf_counter()
        if suffix in STEP_EXTENSIONS:
            mesh, fmt = self._load_step(path)
        else:
            mesh, fmt = self._load_native(path, suffix)

        mesh = self._post_process(mesh)
        elapsed = time.perf_counter() - t0

        return ImportResult(
            mesh=mesh,
            source_path=path,
            format=fmt,
            import_time_s=elapsed,
        )

    # ------------------------------------------------------------------
    def _load_native(
        self, path: Path, suffix: str
    ) -> tuple[trimesh.Trimesh, str]:
        scene_or_mesh = trimesh.load(str(path), force="mesh")
        if isinstance(scene_or_mesh, trimesh.Scene):
            mesh = trimesh.util.concatenate(
                [g for g in scene_or_mesh.geometry.values()
                 if isinstance(g, trimesh.Trimesh)]
            )
        else:
            mesh = scene_or_mesh
        return mesh, suffix.lstrip(".")

    def _load_step(self, path: Path) -> tuple[trimesh.Trimesh, str]:
        if not _HAS_OCC:
            raise ImportError(
                "STEP import requires pythonocc-core: "
                "pip install pythonocc-core  (or conda install -c conda-forge pythonocc-core)"
            )

        reader = STEPControl_Reader()
        status = reader.ReadFile(str(path))
        if status != IFSelect_RetDone:
            raise RuntimeError(f"STEP reader returned status {status} for {path}")
        reader.TransferRoots()
        shape = reader.OneShape()

        # Tessellate with OCC and convert to trimesh
        from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
        from OCC.Core.BRep import BRep_Tool
        from OCC.Core.TopExp import TopExp_Explorer
        from OCC.Core.TopAbs import TopAbs_FACE
        from OCC.Core.TopLoc import TopLoc_Location

        BRepMesh_IncrementalMesh(shape, 0.001)   # 1 mm deflection

        vertices_list, faces_list = [], []
        v_offset = 0

        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            face      = explorer.Current()
            location  = TopLoc_Location()
            tri_surf, *_ = BRep_Tool.Triangulation_s(face, location)
            if tri_surf is None:
                explorer.Next()
                continue

            trsf   = location.IsIdentity() and np.eye(4) or None
            n_verts = tri_surf.NbNodes()
            n_tris  = tri_surf.NbTriangles()

            verts = np.array(
                [[tri_surf.Node(i + 1).X(),
                  tri_surf.Node(i + 1).Y(),
                  tri_surf.Node(i + 1).Z()]
                 for i in range(n_verts)]
            )
            tris = np.array(
                [list(tri_surf.Triangle(i + 1).Get())
                 for i in range(n_tris)], dtype=np.int64
            ) - 1   # OCC is 1-indexed

            vertices_list.append(verts)
            faces_list.append(tris + v_offset)
            v_offset += n_verts
            explorer.Next()

        all_verts = np.vstack(vertices_list)
        all_faces = np.vstack(faces_list)
        mesh      = trimesh.Trimesh(vertices=all_verts, faces=all_faces)
        return mesh, "step"

    # ------------------------------------------------------------------
    def _post_process(self, mesh: trimesh.Trimesh) -> trimesh.Trimesh:
        if self.scale_to_meters and _looks_like_millimetres(mesh):
            mesh.apply_scale(1e-3)

        if self.merge_vertices:
            mesh.merge_vertices(digits_vertex=5)

        if self.fix_normals:
            trimesh.repair.fix_normals(mesh)
            trimesh.repair.fix_winding(mesh)

        if self.auto_center:
            mesh.vertices -= mesh.centroid

        return mesh


# ---------------------------------------------------------------------------
# Heuristic: millimetre detection
# ---------------------------------------------------------------------------

def _looks_like_millimetres(mesh: trimesh.Trimesh) -> bool:
    """Return True when the bounding box suggests the mesh is in mm, not m."""
    dims = mesh.bounds[1] - mesh.bounds[0]
    max_dim = dims.max()
    return max_dim > 50.0   # > 5 cm in metres is implausible for small parts
