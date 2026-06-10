# Applicable Standards

This document lists the normative and informative standards addressed by the
ToF-CAD Verification Pipeline.

---

## Safety Standards (Optoelectronic / ToF sensors)

### IEC 61496-1:2020
**Non-contact safety devices — Part 1: General requirements and tests**
- Defines performance requirements for safety light curtains, camera-based guards, and ToF-based area scanners.
- Relevant sections: §5.3 (detection capability), §6.2 (response time), §7 (documentation).
- Applied in pipeline: depth-coverage rule (≥60% field fill), range utilisation check.

### IEC 61496-2:2013+A1:2018
**Active opto-electronic protective devices (AOPDs) — Type 2/4**
- Specifies Type 4 (highest SIL) AOPD requirements including multi-path resistance.
- Relevant sections: §5.4 (optical performance), Annex B (ToF-specific guidance).
- Applied in pipeline: surface roughness / planarity rules (multi-path risk).

---

## Functional Safety Frameworks

### IEC 62061:2021
**Safety of machinery — Functional safety of safety-related control systems**
- SILCL (Safety Integrity Level Claim Limit) framework for machine safeguards.
- Relevant sections: §6.7 (hardware fault tolerance), §9.4 (validation).
- Applied in pipeline: overall pipeline verdict maps to SILCL achievability.

### IEC 61508-1:2010 / -2:2010
**Functional safety of E/E/PE safety-related systems (SIL 1–4)**
- Base standard for all derived functional safety standards (ISO 26262, IEC 62061).
- Relevant for sensor SIL assignment when used in safety loops.

### ISO 26262-5:2018
**Road vehicles — Functional safety — Part 5: Product development at hardware level**
- ASIL decomposition and hardware metric requirements for automotive ToF sensors.
- Relevant for Sony IMX556, Infineon MLX75027 (AEC-Q100 sensors).
- SPFM / LFM thresholds drive minimum depth accuracy requirements.

---

## Positioning & Geometry Standards

### ISO 13855:2010
**Machinery safety — Positioning of safeguards with respect to approach speeds**
- Defines minimum stopping distance formula: `S = (K × T) + C`
  where K = approach speed, T = response time, C = additional distance.
- The pipeline's range-utilisation rule verifies the CAD model fits within the
  minimum detection zone defined by this formula.

---

## Metrology & CAD Standards

### ASME Y14.5-2018
**Dimensioning and Tolerancing (GD&T)**
- Applies to the bounding-box and aspect-ratio dimensional rules.
- Flatness, perpendicularity, and profile tolerances inform acceptable mesh deviation.

### ISO 10303 (STEP AP242)
**Product data representation — Mechanical design & managed model based 3D**
- The native format for STEP file import; used for high-fidelity CAD exchange.
- Pipeline's CAD importer implements AP242 tessellation fallback via PythonOCC.

---

## Summary Table

| Standard          | Scope                          | Pipeline Stage | Rules Applied        |
|-------------------|-------------------------------|----------------|----------------------|
| IEC 61496-1       | ESPE general                  | Stage 4, 5     | TOF-002, TOF-003     |
| IEC 61496-2       | AOPD Type 4                   | Stage 4, 5     | TOF-001, TOF-002     |
| IEC 62061         | Machine functional safety     | Stage 5, 6     | LLM audit            |
| IEC 61508         | Generic SIL framework         | Stage 6        | LLM audit            |
| ISO 26262         | Automotive ASIL               | Stage 6        | LLM audit            |
| ISO 13855         | Safeguard positioning         | Stage 4, 5     | TOF-003, LLM audit   |
| ASME Y14.5        | GD&T                          | Stage 5        | DIM-001, DIM-002     |
| ISO 10303 AP242   | STEP CAD format               | Stage 2        | CAD import           |
