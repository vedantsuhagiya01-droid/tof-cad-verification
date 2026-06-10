"""
Real-world 3D ToF sensor specifications catalog.

Sources: Sony IMX556 datasheet, TI OPT8320 datasheet, Infineon MLX75027,
STMicro VL53L5CX, PMD Technologies Flexx2, Microsoft Azure Kinect MT9V024.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class ToFSensorSpec:
    """Immutable hardware specification for a commercial ToF sensor."""

    model: str
    manufacturer: str

    # Imager geometry
    resolution_h: int        # pixels
    resolution_v: int        # pixels
    pixel_pitch_um: float    # µm

    # Optics
    h_fov_deg: float         # degrees
    v_fov_deg: float         # degrees
    min_range_m: float       # metres
    max_range_m: float       # metres

    # Temporal
    max_fps: int
    modulation_freq_mhz: float

    # Depth accuracy
    accuracy_mm_1m: float    # ±mm at 1 m target
    depth_resolution_mm: float

    # Illumination
    illumination_wavelength_nm: int
    illumination_power_mw: float

    # Interface
    interface: str           # e.g. "MIPI CSI-2", "USB 3.0", "SPI"
    application_domain: str  # "automotive" | "industrial" | "consumer" | "robotics"

    # Standards compliance
    standards: list[str] = field(default_factory=list)

    @property
    def pixel_count(self) -> int:
        return self.resolution_h * self.resolution_v

    @property
    def aspect_ratio(self) -> float:
        return self.resolution_h / self.resolution_v

    @property
    def range_span_m(self) -> float:
        return self.max_range_m - self.min_range_m


# ---------------------------------------------------------------------------
# Commercial sensor catalog
# ---------------------------------------------------------------------------

SENSOR_CATALOG: dict[str, ToFSensorSpec] = {
    # Sony IMX556 — automotive-grade QVGA iToF
    "sony_imx556": ToFSensorSpec(
        model="IMX556",
        manufacturer="Sony Semiconductor Solutions",
        resolution_h=640,
        resolution_v=480,
        pixel_pitch_um=10.0,
        h_fov_deg=90.0,
        v_fov_deg=67.5,
        min_range_m=0.2,
        max_range_m=10.0,
        max_fps=120,
        modulation_freq_mhz=100.0,
        accuracy_mm_1m=10.0,
        depth_resolution_mm=1.0,
        illumination_wavelength_nm=940,
        illumination_power_mw=800,
        interface="MIPI CSI-2 (4-lane)",
        application_domain="automotive",
        standards=["AEC-Q100", "ISO 26262 ASIL-B", "IEC 61496-2"],
    ),

    # Texas Instruments OPT8320 — industrial compact iToF
    "ti_opt8320": ToFSensorSpec(
        model="OPT8320",
        manufacturer="Texas Instruments",
        resolution_h=80,
        resolution_v=60,
        pixel_pitch_um=15.0,
        h_fov_deg=74.0,
        v_fov_deg=57.0,
        min_range_m=0.1,
        max_range_m=4.0,
        max_fps=150,
        modulation_freq_mhz=12.0,
        accuracy_mm_1m=14.0,
        depth_resolution_mm=2.0,
        illumination_wavelength_nm=850,
        illumination_power_mw=200,
        interface="SPI + USB 3.0",
        application_domain="industrial",
        standards=["IEC 62061", "IEC 61508 SIL-2"],
    ),

    # Infineon MLX75027 — VCSEL-based automotive
    "infineon_mlx75027": ToFSensorSpec(
        model="MLX75027",
        manufacturer="Infineon Technologies (Melexis)",
        resolution_h=640,
        resolution_v=480,
        pixel_pitch_um=12.0,
        h_fov_deg=95.0,
        v_fov_deg=72.0,
        min_range_m=0.1,
        max_range_m=15.0,
        max_fps=90,
        modulation_freq_mhz=100.0,
        accuracy_mm_1m=8.0,
        depth_resolution_mm=0.8,
        illumination_wavelength_nm=940,
        illumination_power_mw=1200,
        interface="MIPI CSI-2 (4-lane)",
        application_domain="automotive",
        standards=["AEC-Q100", "ISO 26262 ASIL-C", "IEC 61496-2"],
    ),

    # STMicro VL53L5CX — miniature 8×8 zone proximity ToF
    "st_vl53l5cx": ToFSensorSpec(
        model="VL53L5CX",
        manufacturer="STMicroelectronics",
        resolution_h=8,
        resolution_v=8,
        pixel_pitch_um=300.0,
        h_fov_deg=65.0,
        v_fov_deg=65.0,
        min_range_m=0.02,
        max_range_m=4.0,
        max_fps=60,
        modulation_freq_mhz=52.0,
        accuracy_mm_1m=35.0,
        depth_resolution_mm=5.0,
        illumination_wavelength_nm=940,
        illumination_power_mw=40,
        interface="I2C / SPI",
        application_domain="consumer",
        standards=["CE", "FCC", "IEC 62368-1"],
    ),

    # PMD Technologies Flexx2 — industrial machine vision
    "pmd_flexx2": ToFSensorSpec(
        model="Flexx2",
        manufacturer="PMD Technologies",
        resolution_h=352,
        resolution_v=287,
        pixel_pitch_um=12.0,
        h_fov_deg=62.0,
        v_fov_deg=45.0,
        min_range_m=0.1,
        max_range_m=7.5,
        max_fps=100,
        modulation_freq_mhz=30.0,
        accuracy_mm_1m=5.0,
        depth_resolution_mm=0.5,
        illumination_wavelength_nm=850,
        illumination_power_mw=450,
        interface="USB 3.0",
        application_domain="robotics",
        standards=["CE", "IEC 61496-1", "IEC 62061", "ISO 13855"],
    ),

    # Microsoft Azure Kinect (MT9V024-based) — research / perception
    "microsoft_azure_kinect": ToFSensorSpec(
        model="Azure Kinect DK (ToF module)",
        manufacturer="Microsoft",
        resolution_h=1024,
        resolution_v=1024,
        pixel_pitch_um=3.5,
        h_fov_deg=120.0,
        v_fov_deg=120.0,
        min_range_m=0.25,
        max_range_m=5.46,
        max_fps=30,
        modulation_freq_mhz=80.0,
        accuracy_mm_1m=11.0,
        depth_resolution_mm=1.0,
        illumination_wavelength_nm=860,
        illumination_power_mw=None,   # type: ignore[arg-type]
        interface="USB 3.1",
        application_domain="robotics",
        standards=["CE", "FCC"],
    ),
}


def get_sensor(model_key: str) -> ToFSensorSpec:
    """Return a sensor spec from the catalog, raising KeyError if unknown."""
    if model_key not in SENSOR_CATALOG:
        available = ", ".join(SENSOR_CATALOG.keys())
        raise KeyError(f"Unknown sensor '{model_key}'. Available: {available}")
    return SENSOR_CATALOG[model_key]
