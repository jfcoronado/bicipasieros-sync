# Plan

## Design

### Display keys (equal as shown)

`display_key(value, places)` returns
`Decimal(str(value)).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)`, where
`value` is the published two-decimal number. Distance uses 1 place (0.1 km) and
elevation 0 places (1 m). This matches strava-app's half-up `format_number` and the
browser's `Intl`, so "equal on the page" and "equal in the ranking" are the same
thing.

`fold_name(name)` is Unicode NFD with combining marks removed, then `casefold()`,
compared by code point. The web app's `fold` matches it for the Latin names used
here.

`id_key(athlete_id)` is `(0, int(id))` for digit strings and `(1, id)` otherwise.

### Annual ranking (`batch_process`)

Replace `cached_data.sort(key=distance)` and the sequential ranks with:

1. Sort by `(-display_key(distance, 1), -display_key(elevation, 0),
   fold_name(name), id_key(athlete_id))`. Rows already carry `athlete_id` (spec 006).
2. Assign `rank = index + 1`, unless both display keys equal the previous row's,
   in which case the row takes the previous rank. This gives 1, 2, 2, 4.

### Monthly winners (`compute_monthly_leaders_for_all_unique`)

Replace each `max(eligible, key=…)` with the first element of `eligible` sorted by
`(-key(category), -key(other category), fold_name(name), id_key(id))`. Keys come
from the values that are published: distance `round(m / 1000, 2)` then
`display_key(…, 1)`, and elevation `round(m, 2)` then `display_key(…, 0)`. Monthly
totals already hold both metrics per athlete. The uniqueness filter is unchanged
and runs first.

## Gates

- **Request volume:** unchanged.
- **Partial or misleading data:** none; only ordering changes.
- **Shared schema:** `rank` may repeat. The fields, units and published precision
  are unchanged. Documented identically in both `AGENTS.md`. **Deploy after
  strava-app spec 005**, whose podium handles repeated ranks.
- **Reauthorization race:** none.
- **Incremental and full paths:** both reach the same ranking code; the existing
  batch tests run in both modes.
- **Rollback:** revert this change before reverting strava-app's.

## Tests

- Annual: ties on distance broken by elevation; full ties share a rank with the
  next skipped (1, 2, 2, 4); three-way ties; all athletes at 0; names differing only
  in accents or capitals; equal names broken by ID; values differing below display
  precision count as equal (5234.61 vs 5234.64 km; 100.4 vs 99.6 m, which both show
  as 100 m); every permutation of the tokens gives the same `data` array.
- Monthly: tie broken by the other category, then name, then ID; uniqueness still
  applies first; the result is independent of input order.
- Existing tests keep passing. Any that relied on input order for equal totals are
  updated to the rule and noted in the evidence.
