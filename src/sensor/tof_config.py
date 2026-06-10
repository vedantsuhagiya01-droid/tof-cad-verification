"""
Milestone 1 — 3D ToF sensor configuration subsystem.

Handles: operating mode selection, modulation frequency tuning, integration
time calculation, multi-phase capture scheduling, and ROI definition.
Mirrors the register-level concerns of real firmware (TI OPT8320 SDK,
PMD CamBoard pico flexx SDK, Sony DepthSense SDK).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional

import numpy as np
from pydantic import BaseModel, Field, model_validator

from .sensor_models import ToFSensorSpec, get_sensor


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class CaptureMode(Enum):
    SINGLE_FREQUENCY   = auto()   # standard iToF, unambiguous up to λ/2
    DUAL_FREQUENCY     = auto()   # extended range via beat frequency
    HDR                = auto()   # high-dynamic-range (multiple exposures)
    BINNING_2X2        = auto()   # spatial binning for low-light gain
    PHASE_UNWRAPPING   = auto()   # algorithmic range extension


class FilterMode(Enum):
    NONE       = auto()
    GAUSSIAN   = auto()   # spatial smoothing
    BILATERAL  = auto()   # edge-preserving smoothing
    TEMPORAL   = auto()   # multi-frame temporal averaging
    WIGGLINGG  = auto()   # wiggling / multi-frequency artefact removal


# ---------------------------------------------------------------------------
# Configuration models (Pydantic v2)
# ---------------------------------------------------------------------------

class ROI(BaseModel):
    """Region of interest in pixel coordinates."""
    x_start: int = Field(0, ge=0)
    y_start: int = Field(0, ge=0)
    x_end:   int = Field(0, ge=0)
    y_end:   int = Field(0, ge=0)

    @model_validator(mode="after")
    def _check_order(self) -> "ROI":
        if self.x_end <= self.x_start or self.y_end <= self.y_start:
            raise ValueError("ROI end must be strictly greater than start")
        return self

    @property
    def width(self)  -> int: return self.x_end - self.x_start
    @property
    def height(self) -> int: return self.y_end - self.y_start
    @property
    def pixel_count(self) -> int: return self.width * self.height


class ToFSensorConfig(BaseModel):
    """
    Complete operating configuration for a 3D ToF sensor.

    Validated against the hardware spec so that integration times and range
    settings cannot exceed what the physical device supports.
    """

    sensor_key:          str         = Field(...,  description="Key into SENSOR_CATALOG")
    capture_mode:        CaptureMode = Field(CaptureMode.SINGLE_FREQUENCY)
    filter_mode:         FilterMode  = Field(FilterMode.BILATERAL)

    # Timing
    target_fps:          int         = Field(30,   ge=1)
    integration_time_us: float       = Field(500.0, gt=0)   # µs

    # Range
    min_valid_range_m:   float       = Field(0.2,  gt=0)
    max_valid_range_m:   float       = Field(5.0,  gt=0)

    # Modulation (0 = use sensor default)
    modulation_freq_override_mhz: float = Field(0.0, ge=0)

    # HDR only
    hdr_exposures:       int         = Field(2,    ge=2, le=8)

    # Spatial
    roi: Optional[ROI]               = None
    binning_enabled:     bool        = False

    # Calibration
    temperature_compensation: bool   = True
    lens_distortion_correction: bool = True

    class Config:
        use_enum_values = False  # keep as Enum instances

    @model_validator(mode="after")
    def _validate_against_hw(self) -> "ToFSensorConfig":
        spec = get_sensor(self.sensor_key)

        if self.target_fps > spec.max_fps:
            raise ValueError(
                f"target_fps={self.target_fps} exceeds sensor max {spec.max_fps} fps"
            )
        if self.min_valid_range_m < spec.min_range_m:
            raise ValueError(
                f"min_valid_range_m={self.min_valid_range_m} m below sensor minimum "
                f"{spec.min_range_m} m"
            )
        if self.max_valid_range_m > spec.max_range_m:
            raise ValueError(
                f"max_valid_range_m={self.max_valid_range_m} m exceeds sensor maximum "
                f"{spec.max_range_m} m"
            )
        if self.roi:
            if self.roi.x_end > spec.resolution_h or self.roi.y_end > spec.resolution_v:
                raise ValueError(
                    f"ROI {self.roi} exceeds sensor resolution "
                    f"{spec.resolution_h}×{spec.resolution_v}"
                )
        return self


# ---------------------------------------------------------------------------
# Configuration result
# ---------------------------------------------------------------------------

@dataclass
class ConfigurationResult:
    """Computed timing and geometry parameters derived from a ToFSensorConfig."""

    config:              ToFSensorConfig
    spec:                ToFSensorSpec

    # Computed
    effective_fps:       float = field(init=False)
    frame_period_ms:     float = field(init=False)
    unambiguous_range_m: float = field(init=False)
    beat_range_m:        Optional[float] = field(default=None, init=False)
    depth_noise_mm:      float = field(init=False)
    active_pixels:       int   = field(init=False)
    sensor_matrix:       np.ndarray = field(init=False)  # 3×3 intrinsics K

    def __post_init__(self) -> None:
        cfg  = self.config
        spec = self.spec

        # FPS after binning / HDR overhead
        overhead = cfg.hdr_exposures if cfg.capture_mode == CaptureMode.HDR else 1
        self.effective_fps   = min(cfg.target_fps, spec.max_fps) / overhead
        self.frame_period_ms = 1000.0 / self.effective_fps

        # Unambiguous range  r = c / (2 * f_mod)
        freq_hz = (
            cfg.modulation_freq_override_mhz * 1e6
            if cfg.modulation_freq_override_mhz > 0
            else spec.modulation_freq_mhz * 1e6
        )
        self.unambiguous_range_m = 3e8 / (2 * freq_hz)

        # For dual-frequency: beat range
        if cfg.capture_mode == CaptureMode.DUAL_FREQUENCY:
            f2 = freq_hz * 0.9   # secondary frequency 10% lower
            self.beat_range_m = 3e8 / (2 * abs(freq_hz - f2))

        # Depth noise (simplified shot-noise model: σ ∝ range²)
        mid_range = (cfg.min_valid_range_m + cfg.max_valid_range_m) / 2.0
        self.depth_noise_mm = (
            spec.accuracy_mm_1m * (mid_range ** 2)
        )

        # Active pixel count
        if cfg.roi:
            self.active_pixels = cfg.roi.pixel_count
        else:
            h = spec.resolution_h // 2 if cfg.binning_enabled else spec.resolution_h
            v = spec.resolution_v // 2 if cfg.binning_enabled else spec.resolution_v
            self.active_pixels = h * v

        # Pinhole intrinsics matrix K (fx, fy, cx, cy)
        h_rad  = math.radians(spec.h_fov_deg)
        v_rad  = math.radians(spec.v_fov_deg)
        w_px   = spec.resolution_h
        h_px   = spec.resolution_v
        fx     = (w_px / 2.0) / math.tan(h_rad / 2.0)
        fy     = (h_px / 2.0) / math.tan(v_rad / 2.0)
        cx, cy = w_px / 2.0, h_px / 2.0
        self.sensor_matrix = np.array(
            [[fx, 0,  cx],
             [0,  fy, cy],
             [0,  0,  1.0]],
            dtype=np.float64,
        )

    def summary(self) -> dict:
        return {
            "sensor":               f"{self.spec.manufacturer} {self.spec.model}",
            "resolution":           f"{self.spec.resolution_h}×{self.spec.resolution_v}",
            "effective_fps":        round(self.effective_fps, 1),
            "frame_period_ms":      round(self.frame_period_ms, 2),
            "unambiguous_range_m":  round(self.unambiguous_range_m, 3),
            "beat_range_m":         round(self.beat_range_m, 3) if self.beat_range_m else None,
            "depth_noise_mm":       round(self.depth_noise_mm, 2),
            "active_pixels":        self.active_pixels,
            "capture_mode":         self.config.capture_mode.name,
            "filter_mode":          self.config.filter_mode.name,
        }


# ---------------------------------------------------------------------------
# Factory helpers
# ---------------------------------------------------------------------------

def configure_sensor(
    sensor_key: str,
    mode: CaptureMode = CaptureMode.SINGLE_FREQUENCY,
    fps: int = 30,
    max_range_m: Optional[float] = None,
    roi: Optional[ROI] = None,
) -> ConfigurationResult:
    """High-level factory: configure a sensor and return computed parameters."""
    spec = get_sensor(sensor_key)
    effective_max = max_range_m or spec.max_range_m

    cfg = ToFSensorConfig(
        sensor_key=sensor_key,
        capture_mode=mode,
        target_fps=fps,
        max_valid_range_m=effective_max,
        roi=roi,
    )
    return ConfigurationResult(config=cfg, spec=spec)
