# ADR-0002: Keep reference data and mobile reconstruction separate

- **Status:** Accepted
- **Decision:** PNOA-derived reference data, street-level observations and fused outputs remain distinct, versioned layers.

## Context

Airborne and street-level sensors observe different surfaces at different times and with different uncertainty. Destructive blending would remove provenance and make errors difficult to diagnose.

## Consequences

- Fusion is a later, inspectable operation.
- Conflicting geometry can coexist until reviewed.
- Every derived object points to source datasets and processing runs.
- Reprocessing one source does not overwrite the original data.
