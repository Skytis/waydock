# SPDX-License-Identifier: GPL-3.0-or-later
"""Stream timing independent of OBS's multitrack frame-count duration bug."""
import math
import time
from collections import deque


class StreamClock:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.active = None
        self.start = None
        self.estimated = False
        self.samples = deque(maxlen=120)
        self.rate = None
        self.calibrated = False
        self.disconnected = False
        self.last_raw = None

    def disconnect(self):
        if self.active is False:
            self._reset(None)  # the next start may happen while disconnected
        self.disconnected = True

    def event(self, state):
        if state == 'OBS_WEBSOCKET_OUTPUT_STOPPED':
            self._reset(False)
        elif state == 'OBS_WEBSOCKET_OUTPUT_STARTED' and (self.start is None or self.estimated or self.active is not True):
            self._reset(True)
            self.start = self.now()

    def _reset(self, active):
        self.active = active
        self.start = None
        self.estimated = False
        self.samples.clear()
        self.rate = None
        self.calibrated = False
        self.last_raw = None

    def update(self, active, duration_ms, reconnecting=False):
        now = self.now()
        raw = float(duration_ms) / 1000
        if self.disconnected:
            # A stream/OBS restart may have happened while no panel could
            # receive events. A lower counter means the old start is unsafe.
            if active and self.last_raw is not None and raw < self.last_raw - 1:
                self._reset(None)
            self.disconnected = False
        self.last_raw = raw
        if not active:
            self._reset(False)
            return self.result(now)
        if self.active is not True:
            observed_start = self.active is False
            self._reset(True)
            if observed_start:
                # Polling fallback if the start event was missed (within one poll).
                self.start = now
        if self.start is not None and not self.estimated:
            return self.result(now)

        # Joining a running stream: infer the aggregate track rate. Never assume
        # a fixed multiplier or use outputTimecode (it has the same OBS bug).
        if reconnecting:
            self.samples.clear()
            return self.result(now)
        if not math.isfinite(raw) or raw < 0:
            return self.result(now)
        if self.calibrated:
            return self.result(now)
        if self.samples and raw < self.samples[-1][1] - 1:
            # Counters can reset on reconnect. Keep a recovered clock, but do
            # not infer a stream start from reset frame counters alone.
            self.samples.clear()
            if self.start is not None:
                self.calibrated = True
                return self.result(now)
        if self.samples and now - self.samples[-1][0] < 0.75:
            return self.result(now)  # duplicate observations from other panels
        self.samples.append((now, raw))
        elapsed = now - self.samples[0][0]
        if elapsed >= 10 and len(self.samples) >= 5:
            # Linear regression reduces per-poll transport/frame timing noise.
            xs = [t - self.samples[0][0] for t, _ in self.samples]
            ys = [d for _, d in self.samples]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            variance = sum((x - mx) ** 2 for x in xs)
            rate = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / variance
            if rate > 0.1:
                self.rate = rate
                fitted_duration = my + rate * (elapsed - mx)
                self.start = now - fitted_duration / rate
                self.estimated = True
                # Refine for a minute, then use elapsed time only. Track changes
                # and reconnections must not subsequently alter the clock rate.
                self.calibrated = elapsed >= 60
        return self.result(now)

    def result(self, now=None):
        now = self.now() if now is None else now
        seconds = None if self.start is None else max(0, int(now - self.start))
        if self.active is not True:
            text, source = '–', 'offline'
        elif seconds is None:
            text, source = 'Measuring…', 'calibrating (opened during stream)'
        else:
            h, remainder = divmod(seconds, 3600)
            m, s = divmod(remainder, 60)
            text = ('≈ ' if self.estimated else '') + f'{h:02d}:{m:02d}:{s:02d}'
            source = 'estimated start; local elapsed time' if self.estimated else 'observed start; local elapsed time'
        return dict(text=text, source=source, seconds=seconds, rate=self.rate)
