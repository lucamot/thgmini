#!/usr/bin/env python3
"""Offline tests for stream_watchdog — the pure port of the iOS app's
StreamWatchdog (thgmini_ios/Sources/Accessory/StreamWatchdog.swift).

The cases mirror tools/stream_watchdog_tests.swift one-for-one, so both
implementations stay in lockstep.  No camera, no USB, no display needed.

Run:  python3 tests/test_stream_watchdog.py
"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import stream_watchdog as sw
from stream_watchdog import (NONE, SOFT_RESTART, FULL_RESTART, GIVE_UP,
                             HEALTHY, RECOVERING, FAILED)

T0 = 1_700_000_000.0


def at(seconds):
    return T0 + seconds


def test_no_session_is_quiet():
    w = sw.StreamWatchdog()
    assert w.evaluate(at(100)) == NONE
    assert not w.is_past_hint(at(100))
    assert w.phase == HEALTHY
    print('ok  no session: evaluate/hint quiet, phase healthy')


def test_healthy_stream_never_stalls():
    w = sw.StreamWatchdog()
    w.note_session_start(at(0), reset_ladder=True)
    for i in range(1, 21):
        w.note_valid_frame(at(i))
        assert w.evaluate(at(i)) == NONE, f'healthy tick {i}'
    assert w.phase == HEALTHY
    assert w.full_restarts == 0 and w.recovery_actions == 0
    print('ok  healthy stream: no stalls, no recovery activity')


def test_hint_before_stall():
    w = sw.StreamWatchdog()
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    assert not w.is_past_hint(at(2.0)), 't=2.0 below hint timeout'
    assert w.evaluate(at(2.0)) == NONE, 't=2.0 no action'
    assert w.is_past_hint(at(3.0)), 't=3.0 past hint timeout'
    assert w.evaluate(at(3.0)) == NONE, 't=3.0 still no action (< stallTimeout)'
    print('ok  hint fires after hint_timeout, before any recovery action')


def test_stall_triggers_soft_restart():
    w = sw.StreamWatchdog()
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    assert w.evaluate(at(5.9)) == NONE, 't=5.9 no action yet'
    assert w.evaluate(at(6.0)) == SOFT_RESTART, 't=6.0 soft restart'
    assert w.phase == RECOVERING
    assert w.recovery_actions == 1, 'one recovery action issued'
    # Idempotent while inside the grace period.
    assert w.evaluate(at(8.0)) == NONE, 'inside grace: none'
    assert w.evaluate(at(13.0)) == NONE, 'inside grace: none'
    print('ok  first stall tick issues exactly one soft restart; grace idempotent')


def test_soft_restart_grace_escalates():
    w = sw.StreamWatchdog()
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    assert w.evaluate(at(6.0)) == SOFT_RESTART, 't=6: soft'
    assert w.evaluate(at(14.0)) == FULL_RESTART, 't=14 (grace 8s): full restart'
    assert w.note_read_failure(at(14.1)), 'executor counts full #1'
    assert w.full_restarts == 1, 'one full restart'
    assert w.phase == RECOVERING, 'still recovering after full restart'
    print('ok  grace elapsed -> full restart; read failure counts the attempt')


def test_valid_frame_resets_ladder():
    w = sw.StreamWatchdog()
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    assert w.evaluate(at(6.0)) == SOFT_RESTART
    assert w.evaluate(at(14.0)) == FULL_RESTART
    assert w.note_read_failure(at(14.1))
    assert w.full_restarts == 1
    w.note_valid_frame(at(15.0))
    assert w.phase == HEALTHY, 'valid frame -> healthy'
    assert w.full_restarts == 0 and w.recovery_actions == 0, 'ladder reset'
    # A later stall starts over from soft restart.
    assert w.evaluate(at(21.0)) == SOFT_RESTART, 'later stall: soft again'
    print('ok  valid frame clears the stall and resets the ladder completely')


def test_full_restart_cap_gives_up():
    w = sw.StreamWatchdog(max_full_restarts=2)
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    # Episode: soft@6, full@14, (session restart keeps ladder) soft@20,
    # full@28, soft@34, full@42 -> over cap.
    assert w.evaluate(at(6.0)) == SOFT_RESTART, 'soft #1'
    assert w.evaluate(at(14.0)) == FULL_RESTART, 'full #1'
    assert w.note_read_failure(at(14.1)), 'full #1 allowed'
    w.note_session_start(at(14.5), reset_ladder=False)  # auto-recovery keeps ladder
    assert w.evaluate(at(20.5)) == SOFT_RESTART, 'soft #2'
    assert w.evaluate(at(28.5)) == FULL_RESTART, 'full #2'
    assert w.note_read_failure(at(28.6)), 'full #2 allowed'
    w.note_session_start(at(29.0), reset_ladder=False)
    assert w.evaluate(at(35.0)) == SOFT_RESTART, 'soft #3'
    assert w.evaluate(at(43.0)) == GIVE_UP, 'over cap -> giveUp'
    assert w.phase == FAILED
    assert w.evaluate(at(50.0)) == NONE, 'failed: quiet'
    print('ok  full-restart cap -> giveUp + failed phase, then quiet')


def test_read_failure_ladder():
    w = sw.StreamWatchdog(max_full_restarts=2)
    w.note_session_start(at(0), reset_ladder=True)
    assert w.note_read_failure(at(1)) is True, 'read failure #1 ok'
    assert w.note_read_failure(at(2)) is True, 'read failure #2 ok'
    assert w.note_read_failure(at(3)) is False, 'read failure #3 over cap'
    assert w.phase == FAILED, 'failed after cap'
    # No session -> always False.
    w2 = sw.StreamWatchdog()
    assert w2.note_read_failure(at(1)) is False, 'no session: no recovery'
    print('ok  read failures consume the ladder; over cap -> False + failed')


def test_session_start_reset_ladder():
    w = sw.StreamWatchdog(max_full_restarts=1)
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    assert w.evaluate(at(6.0)) == SOFT_RESTART
    assert w.evaluate(at(14.0)) == FULL_RESTART
    assert w.note_read_failure(at(14.1))
    assert w.full_restarts == 1
    w.note_session_start(at(15.0), reset_ladder=True)  # user reconnects
    assert w.full_restarts == 0, 'user connect resets ladder'
    assert w.phase == HEALTHY, 'user connect -> healthy'
    print('ok  fresh user connect resets the full-restart ladder')


def test_session_start_keeps_ladder_for_auto_recovery():
    w = sw.StreamWatchdog(max_full_restarts=2)
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    assert w.evaluate(at(6.0)) == SOFT_RESTART
    assert w.evaluate(at(14.0)) == FULL_RESTART
    assert w.note_read_failure(at(14.1))
    w.note_session_start(at(14.5), reset_ladder=False)
    assert w.full_restarts == 1, 'auto-recovery keeps ladder'
    assert w.phase == HEALTHY, 'new session healthy (will re-stall if still broken)'
    print('ok  auto-recovery session start keeps the escalation ladder')


def test_cold_start_stall_uses_session_start():
    w = sw.StreamWatchdog()
    w.note_session_start(at(0), reset_ladder=True)
    assert w.evaluate(at(5.0)) == NONE, 'cold t=5: none'
    assert w.is_past_hint(at(3.0)), 'cold t=3: hint (no frames ever)'
    assert w.evaluate(at(6.0)) == SOFT_RESTART, 'cold t=6: soft restart'
    print('ok  cold start (never any frame) stalls off session_start')


def test_reset_quiets_watchdog():
    w = sw.StreamWatchdog()
    w.note_session_start(at(0), reset_ladder=True)
    w.note_valid_frame(at(0))
    assert w.evaluate(at(6.0)) == SOFT_RESTART  # recovering
    w.reset()
    assert w.phase == HEALTHY, 'reset -> healthy'
    assert w.evaluate(at(100)) == NONE, 'after reset: quiet'
    assert not w.is_past_hint(at(100)), 'after reset: no hint'
    print('ok  user stop / unplug (reset) quiets the watchdog')


def main():
    test_no_session_is_quiet()
    test_healthy_stream_never_stalls()
    test_hint_before_stall()
    test_stall_triggers_soft_restart()
    test_soft_restart_grace_escalates()
    test_valid_frame_resets_ladder()
    test_full_restart_cap_gives_up()
    test_read_failure_ladder()
    test_session_start_reset_ladder()
    test_session_start_keeps_ladder_for_auto_recovery()
    test_cold_start_stall_uses_session_start()
    test_reset_quiets_watchdog()
    print('all stream_watchdog tests passed (12 cases, mirrors the iOS suite)')


if __name__ == '__main__':
    main()