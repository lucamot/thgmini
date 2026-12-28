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

    return server


def main(argv=None):
    server = create_server()
    server.run('stdio')


if __name__ == '__main__':
    main()
