# Deterministic tie-breaking for rankings and monthly winners

**Status:** Implemented
**Created:** 2026-09-30
**Primary spec:** `strava-app/specs/005-tie-breaking/spec.md`

## Intent and baseline drift

`AGENTS.md` §9 notes that equal totals resolve by input order and that sequential
ranks do not define shared positions. The annual sort and monthly `max()` both
depend on `tokens.json` order. This feature applies the rule the operator chose
(recorded in the primary spec) so results never depend on storage order.

## US1 — Rank equal annual totals by the rule (P1)

Independent test: rank fixtures with ties in every input order.

- Given equal distance (at 0.1 km), then more elevation (at 1 m) ranks first.
- Given equal distance and elevation, then both get the same `rank`, the next rank
  is skipped (1, 2, 2, 4), and they are listed by name (ignoring case and accents),
  then by athlete ID.
- Given any permutation of the same authorizations, then the published `data` array
  is identical.

## US2 — Decide monthly ties by the rule (P2)

- Given eligible athletes tied in a category (at display precision), then the one
  with more of the other category that month wins; then name; then athlete ID.
- The existing uniqueness rule (one win per athlete per category per year) applies
  before tie-breaking.

## Requirements

- FR-001: The annual order MUST be distance, elevation (descending, at 0.1 km and
  1 m), name (case- and accent-insensitive), then athlete ID.
- FR-002: `rank` MUST be shared for equal distance and elevation, with the
  following rank skipped.
- FR-003: Monthly winners MUST follow FR-004 of the primary spec.
- FR-004: Published values, units and precision are unchanged; only order, `rank`
  repetition and tied winners change.
- FR-005: `AGENTS.md` §5 and §9 MUST state the rule identically to strava-app.

## Success criteria

- SC-001: Every permutation of the tie fixtures publishes the same snapshot.
- SC-002: No published ranking or winner depends on `tokens.json` order.

## Edge cases

Three-way ties, ties across the podium boundary, all athletes at 0, equal names,
and a tie between a previous winner and a new athlete (uniqueness first).

## Deployment

The strava-app side must deploy first, so the web app already displays repeated
`rank` values correctly when this Function starts publishing them.
