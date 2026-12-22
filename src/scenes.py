#!/usr/bin/env python3
"""scenes — scene presets and emissivity/material tables for thgmini (stub).

Pure module, filled in by step 4 (plan §C.6) and step 5 (plan §F.1).
Planned API (see docs/IMPLEMENTATION_PLAN.md):

  SCENES      dict[name, dict] built-in scene presets (electrical, hvac,
              moisture, mechanical, general) — each sets palette + scale mode
              + eps/ta/refl + enhance/threshold flags
  MATERIALS   dict[name, eps] emissivity table for common targets (skin,
              rubber, painted wall, drywall, wood, water, concrete, ...)
  apply(scene) -> dict of App variables to set (pure; GUI applies)

User-defined scenes persist in ~/.thgmini.json under 'scenes'.
"""