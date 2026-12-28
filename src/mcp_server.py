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

    return server


def main(argv=None):
    server = create_server()
    server.run('stdio')


if __name__ == '__main__':
    main()
