#!/usr/bin/env python3
"""stream_watchdog — pure stream-health detection + auto-recovery ladder.

Ported from the iOS app (`thgmini_ios/Sources/Accessory/StreamWatchdog.swift`,
2026-12-28): the GW192A periodically self-recalibrates (NUC/shutter) and — as
observed in the field — may not resume the stream on its own afterwards.  The
watchdog detects the stall and drives a recovery ladder:

    1. ``SOFT_RESTART`` — re-check/flip the radiometric mode (the USB-side
       equivalent of StopGetStream + InitGetStream) on the same session.
    2. ``FULL_RESTART`` — tear the claim down and reconnect from scratch (up
       to ``max_full_restarts`` times).
    3. ``GIVE_UP``      — recovery ladder exhausted; surface a manual-reconnect
       prompt.

A stall is *any* stretch without a valid frame of ``stall_timeout`` seconds,
whether the camera sends nothing at all (stream stopped) or sends only
degenerate frames (warm-up / post-calibration garbage) — the owner calls
``note_valid_frame`` only for frames that pass the payload validity gate.

Deliberately free of pyusb/tkinter dependencies so the decision logic is
unit-testable offline (see tests/test_stream_watchdog.py, which mirrors the
iOS suite tools/stream_watchdog_tests.swift).

Usage::

    w = StreamWatchdog()
    w.note_session_start(time.time(), reset_ladder=True)   # on connect
    ...
    w.note_valid_frame(time.time())                        # per valid frame
    if w.is_past_hint(time.time()):
        show('camera busy — recalibrating?')               # UI hint only
    action = w.evaluate(now=time.time())                   # ~1 Hz tick
"""

# --- watchdog decisions (at most one per evaluate() call) --------------------
NONE = 'none'            # nothing to do — stream healthy (or no session)
SOFT_RESTART = 'soft'    # re-issue the stream-start nudge on the same session
FULL_RESTART = 'full'    # tear the session down and reconnect from scratch
GIVE_UP = 'giveUp'       # recovery ladder exhausted — manual reconnect needed

# --- watchdog phases ----------------------------------------------------------
HEALTHY = 'healthy'      # valid frames flowing (or no session to watch yet)
RECOVERING = 'recovering'  # recovery in progress (a restart was issued)
FAILED = 'failed'        # recovery ladder exhausted; user action required


class StreamWatchdog:
    """Time-based stall detector + recovery ladder (see module docstring).

    All times are seconds (``time.time()``-style floats) injected by the
    caller, so the class is fully deterministic offline.
    """

    def __init__(self, hint_timeout=2.5, stall_timeout=6.0,
                 recovery_grace=8.0, max_full_restarts=3):
        # UI hint only: after this long without a valid frame, show "camera
        # busy / stream paused" — recovery actions still wait for
        # ``stall_timeout``.  ~2.5 s ≈ 30+ missed frames at 12 fps.
        self.hint_timeout = hint_timeout
        # No valid frame for this long ⇒ stall.  The camera streams ~12–30
        # fps, so 6 s ≈ 70+ missed frames — no false positives on a healthy
        # link, while covering the "few seconds" of a self-calibration.
        self.stall_timeout = stall_timeout
        # Grace after a recovery action before escalating to the next rung.
        self.recovery_grace = recovery_grace
        # Full session restarts allowed per stall episode before giving up.
        self.max_full_restarts = max_full_restarts

        self.phase = HEALTHY
        self.full_restarts = 0     # full restarts issued in this stall episode
        self.recovery_actions = 0  # recovery actions issued in this episode

        self._session_start = None
        self._last_valid_frame = None
        self._recovering_since = None

    # -- owner callbacks -------------------------------------------------------

    def note_session_start(self, now, reset_ladder=True):
        """Call when a stream session starts.  ``reset_ladder=True`` for a
        fresh user-initiated connect; ``False`` when the watchdog itself
        triggered the reconnect (the escalation must survive within one
        stall episode)."""
        self._session_start = now
        self._last_valid_frame = None
        self.phase = HEALTHY
        self._recovering_since = None
        self.recovery_actions = 0
        if reset_ladder:
            self.full_restarts = 0

    def note_valid_frame(self, now):
        """Call on every *valid* frame: clears the stall and resets the
        ladder completely."""
        self._last_valid_frame = now
        self.phase = HEALTHY
        self._recovering_since = None
        self.recovery_actions = 0
        self.full_restarts = 0

    def reset(self):
        """Call on user-initiated stop / disconnect / device removal."""
        self.phase = HEALTHY
        self._session_start = None
        self._last_valid_frame = None
        self._recovering_since = None
        self.full_restarts = 0
        self.recovery_actions = 0

    def note_read_failure(self, now):
        """Record a read error / EOF / session invalidation, or execute a
        watchdog-escalated full restart.  Counts the attempt and returns
        whether recovery should proceed; ``False`` means the ladder is
        exhausted and the owner should surface a manual-reconnect prompt."""
        if self._session_start is None:
            return False
        if self.full_restarts >= self.max_full_restarts:
            self.phase = FAILED
            return False
        self.full_restarts += 1
        self.phase = RECOVERING
        self._recovering_since = now
        return True

    # -- queries ----------------------------------------------------------------

    def is_past_hint(self, now):
        """Whether no valid frame has arrived for at least ``hint_timeout``
        (and a session exists).  Drives the UI "camera busy / recalibrating"
        hint; the recovery actions still wait for the full ``stall_timeout``."""
        if self._session_start is None:
            return False
        reference = (self._last_valid_frame if self._last_valid_frame is not None
                     else self._session_start)
        return now - reference >= self.hint_timeout

    def evaluate(self, now):
        """Evaluate the current state; returns the action to take (at most
        one per call).  Idempotent while waiting out a grace period."""
        if self._session_start is None:
            return NONE
        reference = (self._last_valid_frame if self._last_valid_frame is not None
                     else self._session_start)
        stalled_for = now - reference

        if stalled_for < self.stall_timeout:
            return NONE

        if self.phase == HEALTHY:
            # First tick past the stall timeout: the camera stopped sending
            # valid frames (likely self-recalibrating).  Try the cheapest
            # recovery first.
            self.phase = RECOVERING
            self._recovering_since = now
            self.recovery_actions += 1
            return SOFT_RESTART

        if self.phase == RECOVERING:
            since_recovery = (now - self._recovering_since
                              if self._recovering_since is not None else None)
            if since_recovery is None or since_recovery < self.recovery_grace:
                return NONE
            # Grace elapsed with still no valid frames: escalate to a full
            # session restart.  The executor counts the attempt via
            # ``note_read_failure`` when it actually reconnects, so the check
            # here is just "are any full restarts left?".
            if self.full_restarts >= self.max_full_restarts:
                self.phase = FAILED
                return GIVE_UP
            self._recovering_since = now
            self.recovery_actions += 1
            return FULL_RESTART

        # FAILED: quiet.
        return NONE