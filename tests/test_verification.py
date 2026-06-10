"""Tests for Milestones 5–6: geometric verification and LLM audit structure."""

import json
import pytest
from unittest.mock import MagicMock, patch

import trimesh

from src.verification.geometric import (
    GeometricVerifier, RuleStatus, VerificationReport,
    _rule_watertight, _rule_winding_consistency, _rule_degenerate_faces,
    _rule_normal_outward, _rule_convexity, _rule_depth_coverage,
)
from src.verification.llm_audit import LLMAuditor, AuditReport, AuditFinding


# ---------------------------------------------------------------------------
# Individual rule tests
# ---------------------------------------------------------------------------

class TestGeometricRules:
    def test_watertight_sphere_passes(self, sphere_mesh):
        r = _rule_watertight(mesh=sphere_mesh)
        assert r.status == RuleStatus.PASS
        assert r.score == 1.0

    def test_open_mesh_warns(self, open_mesh):
        r = _rule_watertight(mesh=open_mesh)
        assert r.status == RuleStatus.WARN

    def test_winding_consistent_sphere_passes(self, sphere_mesh):
        r = _rule_winding_consistency(mesh=sphere_mesh)
        assert r.status == RuleStatus.PASS

    def test_degenerate_free_sphere(self, sphere_mesh):
        r = _rule_degenerate_faces(mesh=sphere_mesh)
        assert r.status == RuleStatus.PASS

    def test_normal_outward_sphere(self, sphere_mesh):
        r = _rule_normal_outward(mesh=sphere_mesh)
        assert r.score > 0.85

    def test_convexity_sphere_near_one(self, sphere_mesh):
        r = _rule_convexity(mesh=sphere_mesh)
        assert r.details["convexity_ratio"] > 0.95

    def test_depth_coverage_no_depthmap(self, sphere_mesh):
        r = _rule_depth_coverage(mesh=sphere_mesh, depth_map=None)
        assert r.status == RuleStatus.WARN

    def test_depth_coverage_with_good_dm(self, sphere_mesh):
        import numpy as np
        from src.cad.depth_map import DepthMap
        # Synthetic depth map: 80% valid
        d = np.zeros((60, 80), dtype=np.float32)
        d[:48, :] = 1.5
        dm = DepthMap(depth_m=d)
        r = _rule_depth_coverage(mesh=sphere_mesh, depth_map=dm)
        assert r.status == RuleStatus.PASS


# ---------------------------------------------------------------------------
# Full verifier
# ---------------------------------------------------------------------------

class TestGeometricVerifier:
    def test_runs_all_rules_on_sphere(self, sphere_mesh):
        verifier = GeometricVerifier()
        report   = verifier.verify(sphere_mesh, mesh_name="sphere")
        assert len(report.rules) > 0
        assert report.mesh_name == "sphere"

    def test_verdict_types(self, sphere_mesh):
        report = GeometricVerifier().verify(sphere_mesh)
        assert report.verdict in ("PASS", "WARN", "FAIL")

    def test_overall_score_in_range(self, sphere_mesh):
        report = GeometricVerifier().verify(sphere_mesh)
        assert 0.0 <= report.overall_score <= 1.0

    def test_pass_fail_counts_consistent(self, sphere_mesh):
        report = GeometricVerifier().verify(sphere_mesh)
        total  = report.passed + report.warned + report.failed
        assert total == len(report.rules)

    def test_summary_table_structure(self, sphere_mesh):
        report = GeometricVerifier().verify(sphere_mesh)
        for row in report.summary_table():
            assert "id" in row and "status" in row and "score" in row

    def test_rule_exception_does_not_crash(self, sphere_mesh):
        def bad_rule(**kwargs):
            raise RuntimeError("Deliberate test error")

        verifier = GeometricVerifier(rules=[bad_rule])
        report   = verifier.verify(sphere_mesh)
        assert len(report.rules) == 1
        assert report.rules[0].status == RuleStatus.WARN   # graceful degradation


# ---------------------------------------------------------------------------
# LLM auditor (mocked)
# ---------------------------------------------------------------------------

MOCK_LLM_RESPONSE = json.dumps({
    "overall_verdict": "NEEDS_REVIEW",
    "confidence": 0.75,
    "standards_checked": ["IEC 61496-1", "IEC 61496-2"],
    "findings": [
        {
            "standard": "IEC 61496-2",
            "clause": "§5.4.3",
            "severity": "MAJOR",
            "description": "Depth coverage below required 60% threshold",
            "recommendation": "Increase sensor FOV or reposition camera",
            "compliant": False,
        },
        {
            "standard": "IEC 61496-1",
            "clause": "§6.2",
            "severity": "INFO",
            "description": "Mesh integrity checks passed",
            "recommendation": "No action required",
            "compliant": True,
        },
    ],
})


class TestLLMAuditor:
    def _make_dummy_report(self, sphere_mesh):
        from src.verification.geometric import GeometricVerifier
        return GeometricVerifier().verify(sphere_mesh)

    def test_audit_parses_valid_json(self, sphere_mesh):
        auditor = LLMAuditor(api_key="test-key")
        geo     = self._make_dummy_report(sphere_mesh)

        with patch.object(auditor, "_call_llm", return_value=MOCK_LLM_RESPONSE):
            report = auditor.audit(geo)

        assert isinstance(report, AuditReport)
        assert report.overall_verdict == "NEEDS_REVIEW"
        assert len(report.findings) == 2
        assert report.confidence == 0.75

    def test_audit_handles_invalid_json(self, sphere_mesh):
        auditor = LLMAuditor(api_key="test-key")
        geo     = self._make_dummy_report(sphere_mesh)

        with patch.object(auditor, "_call_llm", return_value="not json at all {{{{"):
            report = auditor.audit(geo)

        assert report.overall_verdict == "NEEDS_REVIEW"
        assert len(report.findings) >= 1
        assert "could not be parsed" in report.findings[0].description

    def test_audit_strips_markdown_fences(self, sphere_mesh):
        auditor = LLMAuditor(api_key="test-key")
        geo     = self._make_dummy_report(sphere_mesh)
        fenced  = "```json\n" + MOCK_LLM_RESPONSE + "\n```"

        with patch.object(auditor, "_call_llm", return_value=fenced):
            report = auditor.audit(geo)

        assert report.overall_verdict == "NEEDS_REVIEW"

    def test_critical_count(self):
        findings = [
            AuditFinding("IEC 61496-2", "§5", "CRITICAL", "x", "y"),
            AuditFinding("IEC 62061",   "§4", "MAJOR",    "x", "y"),
        ]
        report = AuditReport(
            findings=findings,
            standards_checked=["IEC 61496-2"],
            overall_verdict="NON_COMPLIANT",
            confidence=0.9,
        )
        assert report.critical_count == 1
        assert report.major_count == 1

    def test_summary_has_expected_keys(self):
        findings = []
        report   = AuditReport(
            findings=findings,
            standards_checked=["IEC 61496-1"],
            overall_verdict="COMPLIANT",
            confidence=0.8,
            model_used="claude-sonnet-4-6",
        )
        s = report.summary()
        for k in ("verdict", "confidence", "standards", "findings_total", "model"):
            assert k in s
