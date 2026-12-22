#!/usr/bin/env python3
"""measure — measurement tools, results and alarm logic for thgmini (stub).

Pure module, filled in by step 2 (Group A) and step 3 (Group B) of
docs/ROADMAP.md.  Planned API (see docs/IMPLEMENTATION_PLAN.md §2–§3):

  AlarmConfig          dataclass: condition ('off'|'above'|'below'),
                       limit_c, sound
  Tool                 dataclass: id, kind ('spot'|'box'|'line'|'delta'|
                       'hot'|'cold'), sensor-space geometry (row/col),
                       local eps/ta/refl overrides, alarm config, label
  ToolValue            computed readout(s) per tool
  MeasurementManager   tool list + selection + id counter; add/remove/move/
                       resize/set_local/clear; values(T, global_params);
                       check_alarms(values) -> list[AlarmEvent];
                       to_dict()/from_dict() preset round-trip

Geometry is stored in sensor coordinates and mapped to the screen with
_rot_pos/_unrot_pos in the GUI (rotation + mirror must never corrupt it).
"""