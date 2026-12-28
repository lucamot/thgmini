#!/usr/bin/env python3
"""mcp_server — thgmini as an MCP server: the camera's full capability
surface for any MCP-speaking agent (docs/MCP_PLAN.md, decision M2/M3).

Stdio transport, official Python `mcp` SDK (installed as an optional extra —
`pip install mcp`; the GUI and the test suites never need it).  One Session
owns the camera for the server's lifetime: the GUI and this server are
mutually exclusive per camera (one pyusb claim).

Run:  .venv/bin/python src/mcp_server.py        (stdio)

Tool groups (mirroring docs/MCP_PLAN.md):
  M0  session   — camera_list, camera_connect, camera_status,
                  camera_disconnect, set_mode
  M1  radiometry— set_calibration, anchor, set_unit, set_display, snapshot,
                  frame_stats, sample_point, sample_region
  M2  tools     — add/move/set-end/set-rect/remove/clear tools, read_table,
                  set_tool_params, presets, alarms, alarm_events
  M3  capture   — save_jpg, save_radiometric_jpg, record_start/stop,
                  list_saves, read_save
  M4  scenes    — set_material, apply_scene, annotate  (+ resources/prompts)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from session import Session

try:
    from mcp.server.mcpserver import MCPServer, Image
except ImportError:                     # optional extra — degrade gracefully
    MCPServer = None
    Image = None

INSTRUCTIONS = """\
thgmini — a mini THG Start for GW192A-class USB thermal cameras.
You are a thermal technician: connect the camera, aim it, set the material
parameters, measure points/regions/lines/areas, watch alarms, capture
photos and radiometric JPEGs, and review saved frames.
Typical flow: camera_list -> camera_connect -> (set_calibration /
set_display / snapshot / frame_stats / sample_point) -> save_jpg or
save_radiometric_jpg.  Temperatures are °C internally; all tools return
JSON.  The GUI and this server are mutually exclusive (one camera claim).
"""


def create_server(session=None):
    """Build the MCPServer bound to one Session (injectable for tests)."""
    if MCPServer is None:
        raise RuntimeError(
            "the 'mcp' package is not installed — pip install mcp "
            "(optional extra; the GUI works without it)")
    sess = session if session is not None else Session()
    server = MCPServer('thgmini', instructions=INSTRUCTIONS)
    server.session = sess               # tests / resources reach it from here

    # ------------------------------------------------------------ M0 session
    @server.tool(description='List the cameras attached (THG/GOYOJO '
                    '37b4:0102 family). Call before camera_connect.')
    def camera_list() -> dict:
        return sess.camera_list()

    @server.tool(description='Claim the camera, switch to radiometric mode '
                    'and start streaming. On macOS the camera may need an '
                    'unplug/replug during the plug-in race — on failure, '
                    'replug and call again.')
    def camera_connect(wait_s: float = 30.0) -> dict:
        return sess.connect(wait_s=wait_s)

    @server.tool(description='Camera/session state: connection, device '
                    'info, stream mode, fps, frame count, recording.')
    def camera_status() -> dict:
        return sess.status()

    @server.tool(description='Release the camera (GUI can reconnect).')
    def camera_disconnect() -> dict:
        return sess.disconnect()

    @server.tool(description="Switch the camera's thermometry mode: "
                    "'radiometric' or 'video'.")
    def set_mode(mode: str) -> dict:
        return sess.set_mode(mode)

    # ------------------------------------------------------------ M1 radiometry
    @server.tool(description='Set the radiometric parameters: emissivity '
                    '(0.01–1.0), ambient/reflected-air temperature (°C) and '
                    'reflected apparent temperature (%). Only given fields '
                    'change.')
    def set_calibration(eps: float | None = None, ta: float | None = None,
                        refl: float | None = None) -> dict:
        return sess.set_calibration(eps=eps, ta=ta, refl=refl)

    @server.tool(description="Switch the calibration layer: 'display' (THG "
                    "Start screen temperatures) or 'record' (capture-file "
                    "fit).")
    def set_calib_layer(layer: str) -> dict:
        return sess.set_calib_layer(layer)

    @server.tool(description='Per-session anchoring: point the camera at a '
                    'reference object of known temperature and call with it '
                    '— baseGray is solved so the frame mean maps there '
                    '(live_thermo --anchor-c). t_c=None clears the anchor.')
    def anchor(t_c: float | None = None) -> dict:
        return sess.anchor(t_c)

    @server.tool(description="Display unit: 'C', 'F' or 'K' (math stays "
                    "°C; conversion is display-only).")
    def set_unit(unit: str) -> dict:
        return sess.set_unit(unit)

    @server.tool(description='Display settings (any subset): palette '
                    '(thg/ironbow/rainbow/grayscale/white_hot/black_hot/'
                    'arctic), invert, autoscale + manual lo/hi (°C), IR '
                    'enhance, rotation (0/90/180/270), mirror h/v, legend.')
    def set_display(palette: str | None = None, invert: bool | None = None,
                    autoscale: bool | None = None, lo: float | None = None,
                    hi: float | None = None, enhance: bool | None = None,
                    rot: int | None = None, mir_h: bool | None = None,
                    mir_v: bool | None = None, legend: bool | None = None) -> dict:
        return sess.set_display(palette=palette, invert=invert,
                                autoscale=autoscale, lo=lo, hi=hi,
                                enhance=enhance, rot=rot, mir_h=mir_h,
                                mir_v=mir_v, legend=legend)

    @server.tool(description='Snapshot: the rendered live preview as an '
                    'image (palette, OSD temps, markers, tools, optional '
                    'legend gutter). overlay=False gives the bare thermal '
                    'image.')
    def snapshot(overlay: bool = True) -> Image:
        png = sess.snapshot_png(overlay=overlay)
        if png is None:
            return {'ok': False, 'error': 'no frame yet — connect first'}
        return Image(data=png, format='png')

    @server.tool(description='Frame statistics on the smoothed plane: '
                    'Max/Min/Cen/Avg in °C and the display unit, marker '
                    'positions, active display range.')
    def frame_stats() -> dict:
        return sess.frame_stats()

    @server.tool(description='Sample one point: displayed (row, col) as seen '
                    'in the snapshot → temperature + raw gray.')
    def sample_point(row: int, col: int) -> dict:
        return sess.sample_point(row, col)

    @server.tool(description='Sample a rectangular region between two '
                    'displayed points → min/avg/max/area of the smoothed '
                    'plane inside it.')
    def sample_region(row: int, col: int, row2: int, col2: int) -> dict:
        return sess.sample_region(row, col, row2, col2)

    # ------------------------------------------------------------ M2 tools
    @server.tool(description='Add a measurement tool: spot / box / line / '
                    'delta / hot / cold. (row, col) are displayed coords as '
                    'seen in snapshot(); omit both for frame-centre '
                    'auto-placement. Returns the new tool id.')
    def add_tool(kind: str, row: int | None = None,
                 col: int | None = None, label: str | None = None) -> dict:
        return sess.add_tool(kind, row=row, col=col, label=label)

    @server.tool(description='Select a tool (drives highlight/selection in '
                    'snapshots).')
    def select_tool(tool_id: int) -> dict:
        return sess.select_tool(tool_id)

    @server.tool(description='Move a tool by a displayed (dr, dc) offset '
                    '(rotation-aware).')
    def move_tool(tool_id: int, dr: int, dc: int) -> dict:
        return sess.move_tool(tool_id, dr, dc)

    @server.tool(description='Set the second endpoint / drag handle of a box '
                    'or line (displayed coords).')
    def set_tool_end(tool_id: int, row: int, col: int) -> dict:
        return sess.set_tool_end(tool_id, row, col)

    @server.tool(description='Set both corners of a box/line (displayed '
                    'coords).')
    def set_tool_rect(tool_id: int, r0: int, c0: int,
                      r1: int, c1: int) -> dict:
        return sess.set_tool_rect(tool_id, r0, c0, r1, c1)

    @server.tool(description='Point a delta tool at two other tools (ids).')
    def set_tool_refs(tool_id: int, ref_a: int | None = None,
                      ref_b: int | None = None) -> dict:
        return sess.set_tool_refs(tool_id, ref_a, ref_b)

    @server.tool(description='Per-tool radiometric overrides (emissivity / '
                    'ambient / reflected temp); None clears back to global.')
    def set_tool_params(tool_id: int, eps: float | None = None,
                        ta: float | None = None,
                        refl: float | None = None) -> dict:
        return sess.set_tool_params(tool_id, eps=eps, ta=ta, refl=refl)

    @server.tool(description='Delete a tool.')
    def remove_tool(tool_id: int) -> dict:
        return sess.remove_tool(tool_id)

    @server.tool(description='Remove every tool (and alarm events).')
    def clear_tools() -> dict:
        return sess.clear_tools()

    @server.tool(description='The results table as JSON: every tool id, '
                    'label, current value in the display unit (+ °C), area '
                    'extremes and alarm state.')
    def read_table() -> dict:
        return sess.read_table()

    @server.tool(description='Per-tool alarm: enable, above/below °C limits, '
                    'retrigger_s rate-limit, beep flag.')
    def set_alarm(tool_id: int, enabled: bool | None = None,
                  above_c: float | None = None, below_c: float | None = None,
                  retrigger_s: float | None = None,
                  beep: bool | None = None) -> dict:
        return sess.set_alarm(tool_id, enabled=enabled, above_c=above_c,
                              below_c=below_c, retrigger_s=retrigger_s,
                              beep=beep)

    @server.tool(description='Global alarm settings: buzzer on/off and the '
                    're-buzz gap (s) applied to every tool.')
    def set_alarm_globals(beep: bool | None = None,
                          retrigger: float | None = None) -> dict:
        return sess.set_alarm_globals(beep=beep, retrigger=retrigger)

    @server.tool(description='Poll and drain the alarm event queue: fired / '
                    'cleared transitions with tool + value (the agent\'s '
                    'replacement for the GUI alarm banner).')
    def alarm_events() -> dict:
        return sess.alarm_events()

    # ------------------------------------------------------------ M2 presets
    @server.tool(description='Save the current tool set as a named preset '
                    '(persisted in ~/.thgmini.json).')
    def save_preset(name: str) -> dict:
        return sess.save_preset(name)

    @server.tool(description='Apply a saved preset (replaces the tool set).')
    def apply_preset(name: str) -> dict:
        return sess.apply_preset(name)

    @server.tool(description='Delete a saved preset.')
    def delete_preset(name: str) -> dict:
        return sess.delete_preset(name)

    @server.tool(description='List saved preset names.')
    def list_presets() -> dict:
        return sess.list_presets()

    # ------------------------------------------------------------ M3 capture
    @server.tool(description='Save the colourized preview as a JPG in the '
                    'save dir (overlay=False = bare thermal image). '
                    'Returns the full path.')
    def save_jpg(overlay: bool = True) -> dict:
        return sess.save_jpg(overlay=overlay)

    @server.tool(description='Save a radiometric JPEG (raw gray plane + '
                    'calibration embedded in an APP2 segment, D2) — '
                    'reopenable losslessly with read_save.')
    def save_radiometric_jpg() -> dict:
        return sess.save_radiometric_jpg()

    @server.tool(description='Start recording an MP4 (ffmpeg rawvideo pipe, '
                    'as the GUI). Needs ffmpeg on PATH; one frame per live '
                    'frame.')
    def record_start() -> dict:
        return sess.record_start()

    @server.tool(description='Stop the recording and close the MP4. '
                    'Returns path + frame count.')
    def record_stop() -> dict:
        return sess.record_stop()

    @server.tool(description='List the save dir (gallery): name/path/mtime/'
                    'size/radiometric, newest-first.')
    def list_saves() -> dict:
        return sess.list_saves()

    @server.tool(description='Reopen a save (full path or a name inside the '
                    'save dir): radiometric files return meta + stats and '
                    'the current tools re-evaluated over the stored plane.')
    def read_save(path: str) -> dict:
        return sess.read_save(path)

    # ------------------------------------------------------------ M4 extras
    @server.tool(description='Set (or clear with an empty string) the text '
                    'annotation baked into saved JPGs.')
    def set_annotation(text: str) -> dict:
        return sess.set_annotation(text)

    @server.tool(description='List built-in scene presets.')
    def list_scenes() -> dict:
        return sess.list_scenes()

    @server.tool(description='Apply a scene preset (palette + scale mode + '
                    'enhance + eps/ta/refl).')
    def apply_scene(name: str) -> dict:
        return sess.apply_scene(name)

    @server.tool(description='List the emissivity material table.')
    def list_materials() -> dict:
        return sess.list_materials()

    @server.tool(description='Set emissivity from a named material '
                    '(skin/rubber/painted_wall/drywall/wood/water/concrete/'
                    'brick/glossy_metal).')
    def set_material(name: str) -> dict:
        return sess.set_material(name)

    # ------------------------------------------------- M4 resources/prompts
    @server.resource('thgmini://status',
                     description='Live camera/session status (JSON).')
    def res_status() -> str:
        return json.dumps(sess.status())

    @server.resource('thgmini://tools',
                     description='The live results table (JSON).')
    def res_tools() -> str:
        return json.dumps(sess.read_table())

    @server.resource('thgmini://calibration',
                     description='Radiometry + display calibration state '
                     '(JSON).')
    def res_calibration() -> str:
        return json.dumps({'calib': sess.calib, 'eps': sess.eps,
                           'ta': sess.ta, 'refl': sess.refl,
                           'unit': sess.unit, 'palette': sess.palette,
                           'autoscale': sess.autoscale,
                           'lo': sess.lo, 'hi': sess.hi})

    @server.prompt('inspect_electrical_panel',
                   description='Technician runbook: scan an electrical '
                   'panel for hot spots and alarm limits.')
    def prompt_panel() -> str:
        return ('Inspect an electrical panel: 1) camera_connect. '
                '2) apply_scene("electrical"). '
                '3) add_tool("box") over a connector block and read_table. '
                '4) set_alarm(above_c) at the nameplate limit. '
                '5) alarm_events until quiet. '
                '6) snapshot + save_jpg + save_radiometric_jpg. '
                '7) read_save the radiometric file to confirm the numbers.')

    @server.prompt('inspect_hvac_vent',
                   description='Technician runbook: HVAC vent / duct survey '
                   'with delta readings.')
    def prompt_hvac() -> str:
        return ('Survey an HVAC vent: 1) camera_connect. '
                '2) apply_scene("hvac"). '
                '3) add_tool("spot") inside and outside the duct for the '
                'delta; set_tool_refs to pair them. '
                '4) read_table for the deltas. '
                '5) snapshot + save_jpg. '
                '6) camera_disconnect.')

    @server.prompt('moisture_scan',
                   description='Technician runbook: moisture / damp-wall '
                   'scan with a fixed scale.')
    def prompt_moisture() -> str:
        return ('Scan a wall for damp: 1) camera_connect. '
                '2) apply_scene("moisture"). '
                '3) set_material("painted_wall"). '
                '4) add_tool("box") on suspect patches; compare with '
                'read_table. '
                '5) set_annotation with the finding; save_jpg. '
                '6) read_save the radiometric copy for the record.')

    return server


def main(argv=None):
    sess = Session()
    server = create_server(sess)
    try:
        server.run('stdio')
    finally:
        # release the libusb claim (and reap the read thread) before the
        # interpreter finalises libusb — otherwise the daemon worker can
        # race libusb_exit and segfault at shutdown
        sess.disconnect()


if __name__ == '__main__':
    main()
