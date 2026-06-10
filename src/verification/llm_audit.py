"""
Milestone 6 — LLM-based audit against functional-safety and metrology standards.

Standards addressed:
  IEC 61496-1/2  — Non-contact safety devices (ESPE / ToF sensors)
  IEC 62061      — Safety of machinery: functional safety of control systems
  ISO 13855      — Positioning of safeguards w.r.t. approach speeds
  ISO 26262      — Road vehicles functional safety (ASIL decomposition)
  IEC 61508      — Generic functional safety (SIL framework)
  ASME Y14.5     — Dimensioning and tolerancing (GD&T)

The auditor serialises the mesh metadata, depth-map statistics, and
geometric rule results into a structured prompt and calls Claude.  The
response is expected as structured JSON and is validated before returning.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Optional

import anthropic

from .geometric import VerificationReport


# ---------------------------------------------------------------------------
# Standards registry
# ---------------------------------------------------------------------------

STANDARDS = {
    "IEC 61496-1": "General requirements for non-contact safety devices (ESPE)",
    "IEC 61496-2": "Active opto-electronic protective devices (AOPDs) — Type 4",
    "IEC 62061":   "Safety of machinery — functional safety of SRP/CS",
    "ISO 13855":   "Positioning of safeguards w.r.t. approach speeds",
    "ISO 26262":   "Road vehicles — functional safety (ASIL-A to ASIL-D)",
    "IEC 61508":   "Functional safety of E/E/PE safety-related systems (SIL 1-4)",
    "ASME Y14.5":  "Dimensioning and tolerancing (GD&T) — geometry requirements",
}


# ---------------------------------------------------------------------------
# Audit result types
# ---------------------------------------------------------------------------

@dataclass
class AuditFinding:
    standard:    str
    clause:      str
    severity:    str          # "INFO" | "MINOR" | "MAJOR" | "CRITICAL"
    description: str
    recommendation: str
    compliant:   Optional[bool] = None   # None = inconclusive


@dataclass
class AuditReport:
    findings:        list[AuditFinding]
    standards_checked: list[str]
    overall_verdict: str          # "COMPLIANT" | "NON_COMPLIANT" | "NEEDS_REVIEW"
    confidence:      float        # 0.0 – 1.0
    raw_response:    str = ""
    audit_time_s:    float = 0.0
    model_used:      str  = ""

    @property
    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "CRITICAL")

    @property
    def major_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "MAJOR")

    def summary(self) -> dict:
        return {
            "verdict":          self.overall_verdict,
            "confidence":       round(self.confidence, 2),
            "standards":        self.standards_checked,
            "findings_total":   len(self.findings),
            "critical":         self.critical_count,
            "major":            self.major_count,
            "model":            self.model_used,
            "audit_time_s":     round(self.audit_time_s, 2),
        }


# ---------------------------------------------------------------------------
# Auditor
# ---------------------------------------------------------------------------

class LLMAuditor:
    """
    LLM-based compliance auditor using the Anthropic Claude API.

    Parameters
    ----------
    model       : Claude model to use for the audit
    standards   : subset of STANDARDS keys to check (default: all)
    api_key     : Anthropic API key (defaults to ANTHROPIC_API_KEY env var)
    max_tokens  : max tokens for the audit response
    """

    def __init__(
        self,
        model:     str = "claude-sonnet-4-6",
        standards: Optional[list[str]] = None,
        api_key:   Optional[str] = None,
        max_tokens: int = 4096,
    ) -> None:
        self.model      = model
        self.standards  = standards or list(STANDARDS.keys())
        self.max_tokens = max_tokens

        key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self.client = anthropic.Anthropic(api_key=key)

    # ------------------------------------------------------------------
    def audit(
        self,
        geo_report: VerificationReport,
        sensor_summary: Optional[dict] = None,
        depth_stats:    Optional[dict] = None,
        mesh_meta:      Optional[dict] = None,
    ) -> AuditReport:
        """
        Run the LLM audit.

        Combines geometric rule results, sensor configuration, and depth-map
        statistics into a structured prompt and parses the JSON response.
        """
        context = self._build_context(
            geo_report, sensor_summary, depth_stats, mesh_meta
        )
        prompt  = self._build_prompt(context)

        t0 = time.perf_counter()
        raw = self._call_llm(prompt)
        elapsed = time.perf_counter() - t0

        return self._parse_response(raw, elapsed)

    # ------------------------------------------------------------------
    def _build_context(
        self,
        geo: VerificationReport,
        sensor: Optional[dict],
        depth: Optional[dict],
        meta: Optional[dict],
    ) -> dict:
        return {
            "mesh_name":        geo.mesh_name,
            "geometry_verdict": geo.verdict,
            "geometry_score":   round(geo.overall_score, 3),
            "rule_results":     geo.summary_table(),
            "sensor":           sensor or {},
            "depth_stats":      depth or {},
            "mesh_metadata":    meta or {},
            "standards_to_check": {k: STANDARDS[k] for k in self.standards if k in STANDARDS},
        }

    def _build_prompt(self, context: dict) -> str:
        ctx_json = json.dumps(context, indent=2)
        standards_list = "\n".join(
            f"  - {k}: {v}" for k, v in context["standards_to_check"].items()
        )
        return f"""You are a certified functional safety engineer auditing a 3D ToF (Time-of-Flight) sensor CAD verification pipeline.

## Context
The pipeline has performed deterministic geometric analysis on a CAD model intended for use with a 3D ToF sensor system. You must audit the results against the following standards:

{standards_list}

## Analysis Data
```json
{ctx_json}
```

## Task
Perform a thorough compliance audit. For each relevant standard, identify:
1. Which clauses or requirements are relevant to this geometry and sensor configuration.
2. Whether the data indicates compliance, non-compliance, or needs further investigation.
3. Specific findings with severity (INFO / MINOR / MAJOR / CRITICAL).
4. Actionable recommendations.

## Required Output Format
Return ONLY valid JSON with this exact structure (no markdown fences, no extra text):

{{
  "overall_verdict": "COMPLIANT" | "NON_COMPLIANT" | "NEEDS_REVIEW",
  "confidence": <0.0-1.0>,
  "standards_checked": ["IEC 61496-1", ...],
  "findings": [
    {{
      "standard":       "<standard id>",
      "clause":         "<clause number or section>",
      "severity":       "INFO" | "MINOR" | "MAJOR" | "CRITICAL",
      "description":    "<what was found>",
      "recommendation": "<what should be done>",
      "compliant":      true | false | null
    }}
  ]
}}

Be specific: reference actual clause numbers (e.g., IEC 61496-2 §5.4.3), actual measured values from the data, and concrete corrective actions. Do not hallucinate standards not listed above."""

    def _call_llm(self, prompt: str) -> str:
        message = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return message.content[0].text

    def _parse_response(self, raw: str, elapsed: float) -> AuditReport:
        try:
            # Strip accidental markdown fences
            text = raw.strip()
            if text.startswith("```"):
                text = "\n".join(text.split("\n")[1:])
            if text.endswith("```"):
                text = "\n".join(text.split("\n")[:-1])

            data = json.loads(text)
        except json.JSONDecodeError as e:
            return AuditReport(
                findings=[
                    AuditFinding(
                        standard="SYSTEM",
                        clause="N/A",
                        severity="CRITICAL",
                        description=f"LLM response could not be parsed: {e}",
                        recommendation="Retry the audit or inspect raw_response",
                    )
                ],
                standards_checked=self.standards,
                overall_verdict="NEEDS_REVIEW",
                confidence=0.0,
                raw_response=raw,
                audit_time_s=elapsed,
                model_used=self.model,
            )

        findings = [
            AuditFinding(
                standard=    f.get("standard", ""),
                clause=      f.get("clause", ""),
                severity=    f.get("severity", "INFO"),
                description= f.get("description", ""),
                recommendation=f.get("recommendation", ""),
                compliant=   f.get("compliant"),
            )
            for f in data.get("findings", [])
        ]

        return AuditReport(
            findings=        findings,
            standards_checked=data.get("standards_checked", self.standards),
            overall_verdict= data.get("overall_verdict", "NEEDS_REVIEW"),
            confidence=      float(data.get("confidence", 0.5)),
            raw_response=    raw,
            audit_time_s=    elapsed,
            model_used=      self.model,
        )
