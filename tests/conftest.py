"""Shared pytest fixtures."""

import numpy as np
import pytest
import trimesh


@pytest.fixture
def sphere_mesh() -> trimesh.Trimesh:
    """Unit sphere at origin — watertight, normals outward."""
    return trimesh.creation.icosphere(subdivisions=3, radius=0.5)


@pytest.fixture
def box_mesh() -> trimesh.Trimesh:
    """0.2×0.3×0.1 m box — watertight."""
    return trimesh.creation.box(extents=[0.2, 0.3, 0.1])


@pytest.fixture
def open_mesh() -> trimesh.Trimesh:
    """Open plane — not watertight."""
    vertices = np.array([
        [0, 0, 0], [1, 0, 0], [1, 1, 0],
        [0, 1, 0], [0.5, 0.5, 0.1],
    ], dtype=float)
    faces = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4]])
    return trimesh.Trimesh(vertices=vertices, faces=faces)
