"""Tests for Milestone 1 — sensor configuration."""

import math
import pytest
import numpy as np

from src.sensor.sensor_models import SENSOR_CATALOG, get_sensor
from src.sensor.tof_config import (
    ToFSensorConfig, ConfigurationResult, CaptureMode, configure_sensor, ROI,
)


class TestSensorCatalog:
    def test_catalog_non_empty(self):
        assert len(SENSOR_CATALOG) >= 5

    def test_get_known_sensor(self):
        spec = get_sensor("pmd_flexx2")
        assert spec.model == "Flexx2"
        assert spec.max_range_m > 0

    def test_get_unknown_sensor_raises(self):
        with pytest.raises(KeyError, match="Unknown sensor"):
            get_sensor("nonexistent_sensor_xyz")

    def test_all_sensors_have_positive_range(self):
        for key, spec in SENSOR_CATALOG.items():
            assert spec.min_range_m < spec.max_range_m, f"{key} has invalid range"

    def test_pixel_count(self):
        spec = get_sensor("sony_imx556")
        assert spec.pixel_count == 640 * 480


class TestToFSensorConfig:
    def test_valid_config(self):
        cfg = ToFSensorConfig(
            sensor_key="pmd_flexx2",
            target_fps=30,
            max_valid_range_m=5.0,
        )
        assert cfg.sensor_key == "pmd_flexx2"

    def test_fps_exceeds_max_raises(self):
        spec = get_sensor("pmd_flexx2")  # max_fps=100
        with pytest.raises(ValueError, match="target_fps"):
            ToFSensorConfig(sensor_key="pmd_flexx2", target_fps=200)

    def test_range_exceeds_sensor_raises(self):
        spec = get_sensor("st_vl53l5cx")  # max_range=4.0
        with pytest.raises(ValueError, match="max_valid_range_m"):
            ToFSensorConfig(sensor_key="st_vl53l5cx", max_valid_range_m=10.0)

    def test_roi_out_of_bounds_raises(self):
        with pytest.raises(ValueError, match="ROI"):
            ToFSensorConfig(
                sensor_key="pmd_flexx2",
                roi=ROI(x_start=0, y_start=0, x_end=5000, y_end=5000),
            )

    def test_roi_invalid_order_raises(self):
        with pytest.raises(ValueError):
            ROI(x_start=100, y_start=100, x_end=50, y_end=50)


class TestConfigurationResult:
    def test_unambiguous_range_formula(self):
        result = configure_sensor("pmd_flexx2", fps=30)
        spec   = result.spec
        c      = 3e8
        f_mod  = spec.modulation_freq_mhz * 1e6
        expected = c / (2 * f_mod)
        assert math.isclose(result.unambiguous_range_m, expected, rel_tol=1e-6)

    def test_dual_freq_produces_beat_range(self):
        result = configure_sensor("pmd_flexx2", mode=CaptureMode.DUAL_FREQUENCY)
        assert result.beat_range_m is not None
        assert result.beat_range_m > result.unambiguous_range_m

    def test_sensor_matrix_shape(self):
        result = configure_sensor("sony_imx556")
        assert result.sensor_matrix.shape == (3, 3)
        assert result.sensor_matrix[2, 2] == 1.0

    def test_sensor_matrix_focal_positive(self):
        result = configure_sensor("ti_opt8320")
        K = result.sensor_matrix
        assert K[0, 0] > 0 and K[1, 1] > 0

    def test_effective_fps_reduced_for_hdr(self):
        r1 = configure_sensor("pmd_flexx2", fps=30, mode=CaptureMode.SINGLE_FREQUENCY)
        r2 = configure_sensor("pmd_flexx2", fps=30, mode=CaptureMode.HDR)
        assert r2.effective_fps < r1.effective_fps

    def test_summary_contains_expected_keys(self):
        result = configure_sensor("pmd_flexx2")
        s = result.summary()
        for key in ("sensor", "effective_fps", "unambiguous_range_m", "depth_noise_mm"):
            assert key in s
