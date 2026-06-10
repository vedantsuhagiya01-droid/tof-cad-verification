"""Tests for Milestones 2–4: CAD import, simplification, depth map."""

import tempfile
import os
from pathlib import Path

import numpy as np
import pytest
import trimesh

from src.cad.importer import CADImporter, ImportResult, _looks_like_millimetres
from src.cad.simplifier import MeshSimplifier, SimplificationStrategy
from src.cad.depth_map import DepthMapRenderer, DepthMap, extract_outer_shell


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _save_temp_stl(mesh: trimesh.Trimesh) -> Path:
    f = tempfile.NamedTemporaryFile(suffix=".stl", delete=False)
    mesh.export(f.name)
    f.close()
    return Path(f.name)


# ---------------------------------------------------------------------------
# CAD importer
# ---------------------------------------------------------------------------

class TestCADImporter:
    def test_load_stl_sphere(self, sphere_mesh):
        p = _save_temp_stl(sphere_mesh)
        try:
            importer = CADImporter()
            result   = importer.load(p)
            assert isinstance(result, ImportResult)
            assert result.vertex_count > 0
            assert result.face_count > 0
            assert result.format == "stl"
        finally:
            os.unlink(p)

    def test_load_stl_box(self, box_mesh):
        p = _save_temp_stl(box_mesh)
        try:
            result = CADImporter().load(p)
            assert result.is_watertight
        finally:
            os.unlink(p)

    def test_missing_file_raises(self):
        with pytest.raises(FileNotFoundError):
            CADImporter().load("nonexistent_file.stl")

    def test_unsupported_format_raises(self):
        with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
            f.write(b"dummy")
            name = f.name
        try:
            with pytest.raises(ValueError, match="Unsupported format"):
                CADImporter().load(name)
        finally:
            os.unlink(name)

    def test_sha256_populated(self, sphere_mesh):
        p = _save_temp_stl(sphere_mesh)
        try:
            r = CADImporter().load(p)
            assert len(r.sha256) == 64
        finally:
            os.unlink(p)

    def test_import_time_positive(self, box_mesh):
        p = _save_temp_stl(box_mesh)
        try:
            r = CADImporter().load(p)
            assert r.import_time_s > 0
        finally:
            os.unlink(p)

    def test_mm_detection_heuristic(self, box_mesh):
        mm_mesh = box_mesh.copy()
        mm_mesh.apply_scale(1000)   # 200m × 300m — looks like mm
        assert _looks_like_millimetres(mm_mesh)
        assert not _looks_like_millimetres(box_mesh)

    def test_auto_scale_converts_mm_to_m(self, box_mesh):
        mm_mesh = box_mesh.copy()
        mm_mesh.apply_scale(1000)
        p = _save_temp_stl(mm_mesh)
        try:
            r = CADImporter(scale_to_meters=True).load(p)
            dims = r.dimensions_m
            assert dims.max() < 10.0   # back in metres
        finally:
            os.unlink(p)


# ---------------------------------------------------------------------------
# Simplifier
# ---------------------------------------------------------------------------

class TestMeshSimplifier:
    def test_qem_reduces_faces(self, sphere_mesh):
        orig_faces = len(sphere_mesh.faces)
        simp       = MeshSimplifier(strategy=SimplificationStrategy.QEM, target_ratio=0.1)
        result     = simp.simplify(sphere_mesh)
        assert result.simplified_faces < orig_faces
        assert result.reduction_ratio > 0.0

    def test_hausdorff_computed_when_requested(self, box_mesh):
        simp   = MeshSimplifier(
            strategy=SimplificationStrategy.QEM,
            target_ratio=0.5,
            compute_error=True,
        )
        result = simp.simplify(box_mesh)
        assert result.hausdorff_mm is not None
        assert result.hausdorff_mm >= 0

    def test_invalid_ratio_raises(self):
        with pytest.raises(ValueError, match="target_ratio"):
            MeshSimplifier(target_ratio=0.0)

    def test_summary_keys(self, sphere_mesh):
        r = MeshSimplifier().simplify(sphere_mesh)
        s = r.summary()
        for k in ("strategy", "original_faces", "simplified_faces", "reduction_pct"):
            assert k in s


# ---------------------------------------------------------------------------
# Depth map
# ---------------------------------------------------------------------------

class TestDepthMapRenderer:
    def test_render_returns_depth_map(self, sphere_mesh):
        renderer = DepthMapRenderer(width=80, height=60, near_m=0.1, far_m=5.0)
        dm = renderer.render(sphere_mesh)
        assert isinstance(dm, DepthMap)
        assert dm.depth_m.shape == (60, 80)
        assert dm.depth_m.dtype == np.float32

    def test_valid_pixels_present(self, sphere_mesh):
        renderer = DepthMapRenderer(width=80, height=60, near_m=0.1, far_m=5.0)
        dm = renderer.render(sphere_mesh)
        assert dm.valid_ratio > 0.01   # at least 1% of pixels hit something

    def test_pcd_shape(self, sphere_mesh):
        renderer = DepthMapRenderer(width=80, height=60, generate_pcd=True)
        dm = renderer.render(sphere_mesh)
        assert dm.point_cloud is not None
        assert dm.point_cloud.ndim == 2
        assert dm.point_cloud.shape[1] == 3

    def test_uint16_conversion(self, sphere_mesh):
        renderer = DepthMapRenderer(width=40, height=30)
        dm = renderer.render(sphere_mesh)
        u16 = dm.to_uint16(max_range_m=5.0)
        assert u16.dtype == np.uint16
        assert u16.shape == dm.depth_m.shape

    def test_outer_shell_extraction_watertight(self, sphere_mesh):
        shell = extract_outer_shell(sphere_mesh)
        assert isinstance(shell, trimesh.Trimesh)
        assert len(shell.faces) > 0

    def test_depth_stats_keys(self, box_mesh):
        renderer = DepthMapRenderer(width=40, height=30)
        dm = renderer.render(box_mesh)
        for k in ("min_m", "max_m", "mean_m", "valid_ratio"):
            assert k in dm.depth_stats
