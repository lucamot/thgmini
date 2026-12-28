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
# ------------------------------------------------------------- built-in data
# (plan §C.6 / §F.1: scene presets + emissivity table.  Pure data — the GUI
#  and the MCP Session both apply the returned dicts.)

SCENES = {
    'general':    {'palette': 'thg',     'autoscale': True,
                   'eps': 0.91, 'ta': 22.0, 'refl': 20.0, 'enhance': True},
    'electrical': {'palette': 'ironbow', 'autoscale': True,
                   'eps': 0.95, 'ta': 22.0, 'refl': 20.0, 'enhance': True},
    'hvac':       {'palette': 'rainbow', 'autoscale': True,
                   'eps': 0.95, 'ta': 22.0, 'refl': 25.0, 'enhance': False},
    'moisture':   {'palette': 'arctic',  'autoscale': True,
                   'eps': 0.95, 'ta': 22.0, 'refl': 25.0, 'enhance': False},
    'mechanical': {'palette': 'ironbow', 'autoscale': False,
                   'eps': 0.90, 'ta': 22.0, 'refl': 20.0, 'enhance': False,
                   'lo': 10.0, 'hi': 60.0},
}

# Common IR targets (plan §F.1).  eps only; refl is nudged by the caller
# where the scene already carries a value.
MATERIALS = {
    'skin':          0.98,
    'rubber':        0.95,
    'painted_wall':  0.91,
    'drywall':       0.90,
    'wood':          0.85,
    'water':         0.96,
    'concrete':      0.89,
    'brick':         0.91,
    'glossy_metal':  0.25,
}


def apply(scene):
    """Scene name (or an explicit dict) -> dict of variables to set.

    Keys are exactly the ones `Session.set_display` / `set_calibration`
    accept (plus lo/hi when the scene is a manual-scale one).  Raises
    KeyError on an unknown name.
    """
    if isinstance(scene, dict):
        d = scene
    else:
        try:
            d = SCENES[scene]
        except KeyError:
            raise KeyError(f'unknown scene {scene!r} — use one of '
                           + '/'.join(SCENES))
    out = {'palette': d['palette'], 'autoscale': d['autoscale'],
           'enhance': d['enhance'], 'eps': d['eps'], 'ta': d['ta'],
           'refl': d['refl']}
    if not d['autoscale']:
        out['lo'], out['hi'] = d['lo'], d['hi']
    return out


def material_eps(name):
    """Emissivity of a named material; KeyError on unknown names."""
    try:
        return MATERIALS[name]
    except KeyError:
        raise KeyError(f'unknown material {name!r} — use one of '
                       + '/'.join(MATERIALS))
