"""Compact monochrome pill visualization for mic-osd."""

import math
import time

import cairo
import numpy as np

from .base import BaseVisualization, StateManager, VisualizerState


class PillVisualization(BaseVisualization):
    """A compact black pill with white audio bars and state animations."""

    show_preview = False

    PILL_WIDTH = 126
    PILL_HEIGHT = 42
    NUM_BARS = 13
    BAR_WIDTH = 3.0
    BAR_GAP = 3.0
    MIN_HEIGHT = 3.0
    MAX_HEIGHT = 22.0
    NOISE_GATE = 0.006
    INPUT_GAIN = 18.0
    # Deviation meter tuned for this mic feed:
    # ambient ~0.14 RMS, normal speech often only +0.01..0.05 above ambient.
    CALIB_SECONDS = 0.35
    BASELINE_ATTACK = 0.04   # slow rise toward quieter ambient
    BASELINE_RELEASE = 0.18  # follow quieter moments
    DEV_GAIN = 22.0          # map ~0.03 excess → strong bar motion
    DEV_POWER = 0.70         # expand small deviations
    IDLE_HEIGHT = 0.18
    SPEECH_CEILING = 0.95

    # Success animation timing (seconds)
    SUCCESS_SETTLE = 0.18
    SUCCESS_HOLD = 0.45
    SUCCESS_FADE = 0.35

    def __init__(self):
        super().__init__()
        self.num_bars = self.NUM_BARS
        self.bar_heights = np.zeros(self.num_bars, dtype=np.float64)
        self.state_manager = StateManager()
        self._last_update = time.monotonic()
        self._baseline = 0.14
        self._calib_until = 0.0
        self._calib_means = []
        self._ema_dev = 0.0

    @staticmethod
    def _rounded_rect(cr: cairo.Context, x: float, y: float, width: float,
                      height: float, radius: float):
        radius = min(radius, width / 2.0, height / 2.0)
        cr.new_sub_path()
        cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
        cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
        cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
        cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
        cr.close_path()

    @staticmethod
    def _resample(values: np.ndarray, count: int) -> np.ndarray:
        if values is None or len(values) == 0:
            return np.zeros(count, dtype=np.float64)
        values = np.abs(np.asarray(values, dtype=np.float64).reshape(-1))
        if len(values) == count:
            return values
        old_x = np.linspace(0.0, 1.0, len(values))
        new_x = np.linspace(0.0, 1.0, count)
        return np.interp(new_x, old_x, values)

    def set_state(self, state_str: str):
        prev = self.state_manager.current_state
        self.state_manager.set_state_from_string(state_str or "recording")
        if self.state_manager.current_state == VisualizerState.RECORDING and prev != VisualizerState.RECORDING:
            self._baseline = 0.14
            self._calib_until = time.monotonic() + self.CALIB_SECONDS
            self._calib_means = []
            self._ema_dev = 0.0
            self.bar_heights[:] = self.IDLE_HEIGHT

    def update(self, level: float, samples: np.ndarray = None):
        super().update(level, samples)
        now = time.monotonic()
        dt = min(0.05, max(0.001, now - self._last_update))
        self._last_update = now

        self.state_manager.animation_phase = (
            self.state_manager.animation_phase + dt * 7.2
        ) % (2 * math.pi)

        state = self.state_manager.current_state
        positions = np.linspace(0.0, 1.0, self.num_bars)

        if state == VisualizerState.RECORDING:
            # High-sensitivity deviation meter (visual only).
            # On this machine ambient RMS≈0.14 and normal speech often only
            # lifts max by ~0.01–0.05 — absolute thresholds look dead.
            audio = self._resample(samples, self.num_bars)
            if not np.any(audio):
                audio[:] = 0.0
            raw = np.maximum(audio.astype(np.float64), 0.0)

            frame_mean = float(np.mean(raw)) if raw.size else 0.0
            frame_max = float(np.max(raw)) if raw.size else 0.0
            # Robust "quiet part" of frame for baseline updates
            frame_low = float(np.percentile(raw, 25)) if raw.size else 0.0
            now_m = time.monotonic()

            if now_m < self._calib_until:
                if frame_mean > 0.0:
                    self._calib_means.append(frame_mean)
                if self._calib_means:
                    # median ambient during short quiet/calib window
                    self._baseline = float(np.median(self._calib_means))
                phase = self.state_manager.animation_phase
                target = np.full(
                    self.num_bars,
                    self.IDLE_HEIGHT + 0.05 * (0.5 + 0.5 * math.sin(phase * 1.3)),
                )
            else:
                # Baseline tracks quieter energy only (don't climb with speech peaks)
                if frame_low < self._baseline:
                    self._baseline += (frame_low - self._baseline) * self.BASELINE_RELEASE
                else:
                    # very slow upward drift so room noise can settle
                    self._baseline += (frame_low - self._baseline) * self.BASELINE_ATTACK
                self._baseline = float(np.clip(self._baseline, 0.02, 0.30))

                # Per-bar and frame deviations above baseline
                # Use both peak and mean so continuous speech registers even if peaky.
                frame_dev = max(0.0, frame_max - self._baseline, (frame_mean - self._baseline) * 1.4)
                bar_dev = np.maximum(raw - self._baseline, 0.0)

                # Smooth a little so bars don't flicker, but stay responsive
                self._ema_dev = 0.55 * frame_dev + 0.45 * self._ema_dev

                # Nonlinear expand: tiny deviations become visible
                # e.g. dev=0.02 → (0.02*22)^0.7 ≈ 0.55 display energy
                def shape(d):
                    return np.clip((d * self.DEV_GAIN) ** self.DEV_POWER, 0.0, 1.0)

                shaped_bars = shape(bar_dev)
                shaped_frame = float(shape(np.array([self._ema_dev]))[0])

                # Mix global envelope + per-bar texture
                center = 0.75 + 0.25 * np.sin(math.pi * positions)
                phase = self.state_manager.animation_phase
                idle = self.IDLE_HEIGHT + 0.05 * (0.5 + 0.5 * np.sin(phase - positions * 1.4 * math.pi))

                speech = np.clip(
                    0.45 * shaped_frame * center + 0.70 * shaped_bars,
                    0.0,
                    self.SPEECH_CEILING,
                )
                # Always keep some base height so quiet ≠ invisible dots
                target = np.clip(idle * (1.0 - 0.85 * shaped_frame) + speech, 0.0, 1.0)

        elif state == VisualizerState.PROCESSING:
            # Calmer "sending/waiting" look (was previously the active wave).
            # Low idle-style dots with a slow subtle shimmer — not live-mic bars.
            phase = self.state_manager.animation_phase * 0.45
            shimmer = 0.5 + 0.5 * np.sin(phase + positions * math.pi)
            target = 0.06 + 0.10 * shimmer

        elif state == VisualizerState.ERROR:
            blink = 0.25 + 0.75 * abs(
                math.sin(self.state_manager.animation_phase * 2.5)
            )
            target = np.full(self.num_bars, blink)

        elif state == VisualizerState.PAUSED:
            target = np.zeros(self.num_bars)

        elif state == VisualizerState.SUCCESS:
            # Soft settle into a gentle equalized pulse (no bar-checkmark morph).
            elapsed = time.time() - self.state_manager.state_changed_at
            t = min(1.0, elapsed / max(self.SUCCESS_SETTLE, 1e-3))
            ease = 1.0 - (1.0 - t) ** 3
            phase = self.state_manager.animation_phase
            pulse = 0.34 + 0.10 * (0.5 + 0.5 * math.sin(phase * 1.6))
            # Slight center emphasis, calm and intentional
            center = 0.88 + 0.12 * np.sin(math.pi * positions)
            target = np.full(self.num_bars, pulse) * center
            # Blend from whatever heights we had into the settle target via bar_heights smoother
            target = target  # heights already eased by rise/fall below
        else:
            target = np.full(self.num_bars, 0.18)

        rise = 1.0 - math.exp(-dt * 28.0)
        fall = 1.0 - math.exp(-dt * 9.0)
        blend = np.where(target > self.bar_heights, rise, fall)
        self.bar_heights += (target - self.bar_heights) * blend

    def _pill_geometry(self, width: int, height: int):
        pill_w = min(self.PILL_WIDTH, width - 4)
        pill_h = min(self.PILL_HEIGHT, height - 4)
        return (
            (width - pill_w) / 2.0,
            (height - pill_h) / 2.0,
            pill_w,
            pill_h,
        )

    def _success_progress(self) -> tuple[float, float, float]:
        """Return (settle, hold_fade, alpha) for success animation."""
        if self.state_manager.current_state != VisualizerState.SUCCESS:
            return 1.0, 1.0, 1.0
        elapsed = time.time() - self.state_manager.state_changed_at
        settle_t = min(1.0, elapsed / max(self.SUCCESS_SETTLE, 1e-3))
        settle = 1.0 - (1.0 - settle_t) ** 3

        fade_start = self.SUCCESS_SETTLE + self.SUCCESS_HOLD
        if elapsed <= fade_start:
            alpha = 1.0
        else:
            alpha = max(0.0, 1.0 - (elapsed - fade_start) / max(self.SUCCESS_FADE, 1e-3))
            # smooth fade curve
            alpha = alpha * alpha * (3.0 - 2.0 * alpha)
        return settle, 1.0, alpha

    def _success_fade(self) -> float:
        return self._success_progress()[2]

    def draw_background(self, cr: cairo.Context, width: int, height: int):
        x, y, pill_w, pill_h = self._pill_geometry(width, height)
        alpha = self._success_fade()

        # Soft drop shadow
        self._rounded_rect(cr, x, y + 2.0, pill_w, pill_h, pill_h / 2.0)
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.30 * alpha)
        cr.fill()

        # Pill body
        self._rounded_rect(cr, x, y, pill_w, pill_h, pill_h / 2.0)
        cr.set_source_rgba(0.015, 0.015, 0.018, 0.96 * alpha)
        cr.fill_preserve()

        # Subtle success rim glow near the end of a session
        if self.state_manager.current_state == VisualizerState.SUCCESS:
            settle, _, a = self._success_progress()
            # Soft finished rim — no checkmark
            glow = 0.06 + 0.10 * settle
            cr.set_source_rgba(1.0, 1.0, 1.0, glow * a)
            cr.set_line_width(1.1)
            cr.stroke()
        else:
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.075 * alpha)
            cr.set_line_width(1.0)
            cr.stroke()

    def draw(self, cr: cairo.Context, width: int, height: int):
        x, y, pill_w, pill_h = self._pill_geometry(width, height)
        center_x = x + pill_w / 2.0
        center_y = y + pill_h / 2.0
        total_width = (
            self.num_bars * self.BAR_WIDTH
            + (self.num_bars - 1) * self.BAR_GAP
        )
        start_x = center_x - total_width / 2.0

        state = self.state_manager.current_state
        elapsed = time.time() - self.state_manager.state_changed_at
        success_fade = self._success_fade()
        settle = self._success_progress()[0] if state == VisualizerState.SUCCESS else 0.0

        for i in range(self.num_bars):
            bar_x = start_x + i * (self.BAR_WIDTH + self.BAR_GAP)
            height_norm = float(np.clip(self.bar_heights[i], 0.0, 1.0))
            bar_h = self.MIN_HEIGHT + height_norm * (
                self.MAX_HEIGHT - self.MIN_HEIGHT
            )
            bar_center_y = center_y
            opacity = 0.94

            if state == VisualizerState.SUCCESS:
                # Even, calm bars + soft overall fade (no bar-to-checkmark morph)
                opacity *= success_fade
                # tiny inward settle so it feels finished
                bar_h *= 0.92 + 0.08 * (1.0 - settle)
            elif state == VisualizerState.ERROR:
                opacity *= 0.55 + 0.45 * abs(
                    math.sin(self.state_manager.animation_phase * 2.5)
                )

            if opacity <= 0.01:
                continue

            bar_y = bar_center_y - bar_h / 2.0
            radius = min(self.BAR_WIDTH / 2.0, bar_h / 2.0)
            self._rounded_rect(
                cr,
                bar_x,
                bar_y,
                self.BAR_WIDTH,
                bar_h,
                radius,
            )
            cr.set_source_rgba(1.0, 1.0, 1.0, opacity)
            cr.fill()


