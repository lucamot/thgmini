#!/usr/bin/env python3
"""mcp_smoke — scripted end-to-end live session over the MCP surface
(docs/MCP_PLAN.md M4 acceptance: the technician runbook runs with no human
intervention).  Drives the same MCPServer the stdio agent talks to, one
`call_tool` per runbook step, and prints a PASS/FAIL line per step.

Run:  .venv/bin/python tools/mcp_smoke.py
"""
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))

from session import Session                      # noqa: E402
from mcp_server import create_server              # noqa: E402

FAILS = []


def check(name, cond, extra=''):
    print(f'{"ok " if cond else "FAIL"} {name}' + (f' — {extra}' if extra
                                                    else ''))
    if not cond:
        FAILS.append(name)


async def main():
    sess = Session()
    srv = create_server(sess)

    async def call(tool, **kw):
        res = await srv.call_tool(tool, kw)
        return json.loads(res.content[0].text)

    check('camera_connect', (await call('camera_connect'))['ok'])
    check('apply_scene(electrical)',
          (await call('apply_scene', name='electrical'))['ok'])
    check('set_material(rubber)',
          (await call('set_material', name='rubber'))['ok'])
    box = await call('add_tool', kind='box')
    check('add_tool(box)', box['ok'], f"id={box.get('id')}")
    rect = await call('set_tool_rect', tool_id=box['id'],
                      r0=20, c0=20, r1=70, c1=70)
    check('set_tool_rect', rect['ok'])
    spot = await call('add_tool', kind='spot')
    check('add_tool(spot)', spot['ok'])
    alarm = await call('set_alarm', tool_id=spot['id'], enabled=True,
                       above_c=32.0)
    check('set_alarm(above 32C)', alarm['ok'])
    stats = await call('frame_stats')
    check('frame_stats', stats['ok'], f"max={stats.get('max_c')}C")
    snap = await srv.call_tool('snapshot', {'overlay': True})
    check('snapshot(Image)', any(getattr(c, 'type', '') == 'image'
                                 for c in snap.content))
    jpg = await call('save_jpg')
    check('save_jpg', jpg['ok'], os.path.basename(jpg.get('path', '')))
    ann = await call('set_annotation', text='mcp_smoke')
    check('set_annotation', ann['ok'])
    rad = await call('save_radiometric_jpg')
    check('save_radiometric_jpg', rad['ok'],
          os.path.basename(rad.get('path', '')))
    rec = await call('record_start')
    check('record_start', rec['ok'])
    await asyncio.sleep(1.0)
    stop = await call('record_stop')
    check('record_stop', stop['ok'] and stop.get('frames', 0) >= 1,
          f"{stop.get('frames')} frames")
    gal = await call('list_saves')
    check('list_saves', gal['ok'] and len(gal['saves']) >= 3,
          f"{len(gal['saves'])} saves")
    rs = await call('read_save', path=os.path.basename(rad['path']))
    check('read_save(radiometric)', rs['ok'] and rs['radiometric']
          and len(rs['tools']) == 2, f"{len(rs.get('tools', []))} tools")
    table = await call('read_table')
    check('read_table', table['ok'] and len(table['rows']) == 2)
    ev = await call('alarm_events')
    check('alarm_events', ev['ok'])
    st = await srv.read_resource('thgmini://status')
    check('resource status', json.loads(st[0].content)['connected'])
    pr = await srv.get_prompt('inspect_electrical_panel', {})
    check('prompt inspect_electrical_panel',
          'camera_connect' in pr.messages[0].content.text)
    check('camera_disconnect', (await call('camera_disconnect'))['ok'])

    print('MCP SMOKE ' + ('PASS' if not FAILS else
                           f'FAIL ({len(FAILS)}: {FAILS})'))
    return 0 if not FAILS else 1


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))