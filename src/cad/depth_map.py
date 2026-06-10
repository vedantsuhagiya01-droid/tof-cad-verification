"""
Milestone 4 — Outer shell optimisation and depth-map synthesis.

Pipeline:
  1. Extract the outermost visible shell of the mesh (convex-hull fallback
     for non-watertight meshes; signed-distance hull for watertight ones).
  2. Render from a virtual ToF camera viewpoint using ray-casting.
  3. Output a float32 depth image and optionally an organised point cloud.

The sensor intrinsics (K matrix) from tof_config.ConfigurationResult are
used so the synthetic depth map has the same geometry as the real sensor.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import trimesh
from PIL import Image


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class DepthMap:
    """
    Float32 depth image as seen by a virtual ToF camera.

    depth_m[v, u]  = distance along optical axis (metres)
    Valid pixels:  depth_m > 0
    Invalid/sky:   depth_m == 0
    """

    depth_m:      np.ndarray          # (H, W) float32
    point_cloud:  Optional[np.ndarray] = None   # (N, 3) XYZ in camera frame
    K:            Optional[np.ndarray] = None   # 3×3 intrinsics
    render_time_s: float = 0.0
    pose:         np.ndarray = field(default_factory=lambda: np.eye(4))

    @property
    def height(self) -> int: return self.depth_m.shape[0]
    @property
    def width(self) -> int:  return self.depth_m.shape[1]
    @property
    def valid_ratio(self) -> float:
        return float(np.count_nonzero(self.depth_m)) / self.depth_m.size

    @property
    def depth_stats(self) -> dict:
        valid = self.depth_m[self.depth_m > 0]
        if valid.size == 0:
            return {"min": 0, "max": 0, "mean": 0, "std": 0, "valid_ratio": 0}
        return {
            "min_m":      float(valid.min()),
            "max_m":      float(valid.max()),
            "mean_m":     float(valid.mean()),
            "std_m":      float(valid.std()),
            "valid_ratio": round(self.valid_ratio, 4),
        }

    def to_uint16(self, max_range_m: float = 10.0) -> np.ndarray:
        """Normalise depth to uint16 for PNG export."""
        clipped = np.clip(self.depth_m, 0, max_range_m)
        return (clipped / max_range_m * 65535).astype(np.uint16)

    def save_png(self, path: str | Path, max_range_m: float = 10.0) -> None:
        img = Image.fromarray(self.to_uint16(max_range_m), mode="I;16")
        img.save(str(path))

    def save_colormap(self, path: str | Path) -> None:
        """Save false-colour visualisation for human inspection."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(self.width / 100, self.height / 100), dpi=100)
        masked  = np.where(self.depth_m > 0, self.depth_m, np.nan)
        im = ax.imshow(masked, cmap="plasma", origin="upper")
        plt.colorbar(im, ax=ax, label="depth [m]")
        ax.set_axis_off()
        plt.tight_layout(pad=0)
        plt.savefig(str(path), dpi=100)
        plt.close(fig)


# ---------------------------------------------------------------------------
# Outer-shell extraction
# ---------------------------------------------------------------------------

def extract_outer_shell(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """
    Return the outermost visible surface of a mesh.

    For watertight meshes: uses the largest connected component after
    splitting and keeps the exterior orientation.
    For open meshes: falls back to convex hull augmented with the original
    surface to preserve fine features.
    """
    components = mesh.split(only_watertight=False)
    if not components:
        return mesh

    largest = max(components, key=lambda m: m.area)

    if largest.is_watertight:
        trimesh.repair.fix_normals(largest)
        return largest

    # Fallback: blend hull with original surface via Boolean union approximation
    hull = mesh.convex_hull
    blended = trimesh.util.concatenate([hull, largest])
    blended.merge_vertices()
    return blended


# ---------------------------------------------------------------------------
# Depth map renderer
# ---------------------------------------------------------------------------

class DepthMapRenderer:
    """
    Render synthetic depth maps by ray-casting a CAD mesh.

    Parameters
    ----------
    width, height     : output image resolution (matches sensor resolution)
    K                 : 3×3 pinhole intrinsics matrix (from ConfigurationResult)
    near_m, far_m     : valid depth range (mirrors sensor min/max range)
    extract_shell     : pre-extract outer shell before rendering
    generate_pcd      : also produce an organised point cloud
    """

    def __init__(
        self,
        width:  int,
        height: int,
        K: Optional[np.ndarray] = None,
        near_m: float = 0.2,
        far_m:  float = 10.0,
        extract_shell:  bool = True,
        generate_pcd:   bool = True,
    ) -> None:
        self.width  = width
        self.height = height
        self.near_m = near_m
        self.far_m  = far_m
        self.extract_shell = extract_shell
        self.generate_pcd  = generate_pcd

        if K is None:
            # Default: perspective from 60° hFoV
            import math
            fx = (width / 2.0) / math.tan(math.radians(30))
            fy = (height / 2.0) / math.tan(math.radians(22.5))
            K  = np.array([[fx, 0, width/2], [0, fy, height/2], [0, 0, 1]])
        self.K = K.astype(np.float64)

    # ------------------------------------------------------------------
    def render(
        self,
        mesh:  trimesh.Trimesh,
        pose:  Optional[np.ndarray] = None,
    ) -> DepthMap:
        """
        Render a depth map.

        Parameters
        ----------
        mesh : the mesh to render
        pose : 4×4 camera-to-world transform (identity = camera at origin,
               looking down +Z). Default is 1 m in front of mesh centroid.
        """
        t0   = time.perf_counter()
        shell = extract_outer_shell(mesh) if self.extract_shell else mesh

        if pose is None:
            pose = _default_pose(shell, self.far_m)

        # World → camera transform
        cam_to_world = pose
        world_to_cam = np.linalg.inv(cam_to_world)

        # Build ray directions for every pixel (vectorised)
        rays_o, rays_d = _build_rays(self.width, self.height, self.K, world_to_cam)

        # Ray-mesh intersection using trimesh
        intersector = trimesh.ray.ray_triangle.RayMeshIntersector(shell)
        locs, index_ray, _ = intersector.intersects_location(
            ray_origins=rays_o,
            ray_directions=rays_d,
            multiple_hits=False,
        )

        # Build depth image (Z-depth, not Euclidean)
        depth = np.zeros((self.height, self.width), dtype=np.float32)
        if locs.shape[0] > 0:
            # Project hit positions into camera frame and take Z
            locs_h  = np.hstack([locs, np.ones((len(locs), 1))])
            cam_pts = (world_to_cam @ locs_h.T).T[:, :3]
            z_vals  = cam_pts[:, 2]

            # Map ray index → (v, u)
            u_idx = (index_ray % self.width).astype(np.int32)
            v_idx = (index_ray // self.width).astype(np.int32)

            # For each pixel, keep the closest hit
            mask = (z_vals >= self.near_m) & (z_vals <= self.far_m)
            for i in np.where(mask)[0]:
                v, u = int(v_idx[i]), int(u_idx[i])
                z    = float(z_vals[i])
                if depth[v, u] == 0 or z < depth[v, u]:
                    depth[v, u] = z

        pcd = None
        if self.generate_pcd:
            pcd = _depth_to_pcd(depth, self.K)

        elapsed = time.perf_counter() - t0
        return DepthMap(
            depth_m=depth,
            point_cloud=pcd,
            K=self.K,
            render_time_s=elapsed,
            pose=pose,
        )


# ---------------------------------------------------------------------------
# Helper: build ray grid
# ---------------------------------------------------------------------------

def _build_rays(
    width: int, height: int,
    K: np.ndarray,
    world_to_cam: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (N, 3) ray origins and normalised directions in world space."""
    fx, fy = K[0, 0], K[1, 1]
    cx, cy = K[0, 2], K[1, 2]

    u_coords = np.arange(width,  dtype=np.float64)
    v_coords = np.arange(height, dtype=np.float64)
    U, V = np.meshgrid(u_coords, v_coords)   # (H, W)

    # Normalised camera-frame directions
    x_c = (U - cx) / fx
    y_c = (V - cy) / fy
    z_c = np.ones_like(x_c)

    dirs_cam = np.stack([x_c, y_c, z_c], axis=-1).reshape(-1, 3)
    norms     = np.linalg.norm(dirs_cam, axis=1, keepdims=True)
    dirs_cam /= norms

    # Rotate to world space (ignore translation — rays are directional)
    R_cam_to_world = np.linalg.inv(world_to_cam)[:3, :3]
    dirs_world = (R_cam_to_world @ dirs_cam.T).T

    # Ray origins: camera centre in world space
    cam_centre = (np.linalg.inv(world_to_cam) @ np.array([0, 0, 0, 1]))[:3]
    origins    = np.tile(cam_centre, (len(dirs_world), 1))

    return origins.astype(np.float64), dirs_world.astype(np.float64)


# ---------------------------------------------------------------------------
# Helper: depth → point cloud
# ---------------------------------------------------------------------------

def _depth_to_pcd(depth: np.ndarray, K: np.ndarray) -> np.ndarray:
    """Back-project a depth image to a (N, 3) point cloud in camera frame."""
    fx, fy = K[0, 0], K[1, 1]
    cx, cy = K[0, 2], K[1, 2]
    H, W   = depth.shape

    v_idx, u_idx = np.where(depth > 0)
    z = depth[v_idx, u_idx].astype(np.float64)
    x = (u_idx - cx) / fx * z
    y = (v_idx - cy) / fy * z
    return np.stack([x, y, z], axis=-1).astype(np.float32)


# ---------------------------------------------------------------------------
# Helper: default camera pose
# ---------------------------------------------------------------------------

def _default_pose(mesh: trimesh.Trimesh, far_m: float) -> np.ndarray:
    """Place camera 80% of max range in front of the mesh centroid."""
    centroid = mesh.centroid
    max_dim  = (mesh.bounds[1] - mesh.bounds[0]).max()
    distance = min(max_dim * 1.5, far_m * 0.8)
    cam_pos  = centroid + np.array([0.0, 0.0, -distance])

    # Look-at rotation: camera looks toward centroid from cam_pos
    forward = (centroid - cam_pos)
    forward /= np.linalg.norm(forward)
    up       = np.array([0.0, -1.0, 0.0])
    right    = np.cross(up, forward)
    right   /= np.linalg.norm(right)
    up2      = np.cross(forward, right)

    pose = np.eye(4)
    pose[:3, 0] = right
    pose[:3, 1] = up2
    pose[:3, 2] = forward
    pose[:3, 3] = cam_pos
    return pose
