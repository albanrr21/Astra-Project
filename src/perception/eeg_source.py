"""
EEG data source. Always returns the same format, regardless of whether the
origin is a real headband or a simulator:

    {"focus": 0-1, "relax": 0-1, "stress": 0-1}
"""

import os
import time
import random
import threading
from abc import ABC, abstractmethod
from collections import deque


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def metrics_from_band_powers(bands) -> dict:
    """
    Maps average EEG band powers to 0-1 focus/relax/stress metrics.

    `bands` are the 5 average band powers as returned by BrainFlow's
    DataFilter.get_avg_band_powers: (delta, theta, alpha, beta, gamma).

    The ratios are classic engagement/relaxation indices; each is squashed
    into (0, 1) with r / (1 + r). Because these are RATIOS of band powers,
    they are invariant to the signal's amplitude scale — so it does not
    matter that BrainBit reports volts while the synthetic board reports
    other units; the same function works for both.
    """
    delta, theta, alpha, beta, gamma = (max(float(b), 1e-9) for b in bands)

    focus_ratio = beta / (theta + alpha)
    relax_ratio = alpha / (alpha + beta)
    stress_ratio = (beta + gamma) / (alpha + theta)

    squash = lambda r: r / (1.0 + r)
    return {
        "focus": squash(focus_ratio),
        "relax": relax_ratio,  # already in (0, 1) by construction
        "stress": squash(stress_ratio),
    }


def compute_metrics_from_signal(data_2d, eeg_channels, sampling_rate) -> dict | None:
    """
    Runs BrainFlow's band-power pipeline over a (channels x samples) array and
    returns focus/relax/stress, or None if there is not enough clean data.
    Shared by the synthetic board and the real BrainBit headband so both use
    exactly the same DSP.
    """
    from brainflow.data_filter import DataFilter

    try:
        bands, _stddev = DataFilter.get_avg_band_powers(
            data_2d, eeg_channels, sampling_rate, True
        )
        return metrics_from_band_powers(bands)
    except Exception:
        return None


class EEGSource(ABC):
    @abstractmethod
    def start(self): ...

    @abstractmethod
    def read(self) -> dict: ...

    @abstractmethod
    def stop(self): ...


class SyntheticEEGSource(EEGSource):
    """Synthetic EEG via BrainFlow's Synthetic Board. No hardware.

    The focus/relax/stress values blend two components:
    - a scripted 90-second phase cycle (focused -> stressed -> relaxed) that
      gives the demo its dynamics, and
    - real band-power metrics computed from the board's signal with the same
      DSP pipeline (get_avg_band_powers) that the real headband uses.
    """

    def start(self):
        from brainflow.board_shim import BoardShim, BrainFlowInputParams, BoardIds

        board_id = BoardIds.SYNTHETIC_BOARD.value
        params = BrainFlowInputParams()
        self._board = BoardShim(board_id, params)
        self._board.prepare_session()
        self._board.start_stream()
        self._sampling_rate = BoardShim.get_sampling_rate(board_id)
        self._eeg_channels = BoardShim.get_eeg_channels(board_id)
        self._t0 = time.time()

    def _scripted_base(self) -> tuple:
        elapsed = time.time() - self._t0
        phase = (elapsed % 90) / 90.0

        if phase < 0.4:
            return (0.75, 0.4, 0.3)   # focus, relax, stress
        elif phase < 0.7:
            return (0.35, 0.2, 0.8)
        else:
            return (0.3, 0.85, 0.15)

    def _band_metrics(self) -> dict | None:
        """Band-power metrics from the last ~1s of signal, or None if the
        buffer is still too short (first cycles after start)."""
        data = self._board.get_current_board_data(self._sampling_rate)
        if data.shape[1] < self._sampling_rate:
            return None
        return compute_metrics_from_signal(data, self._eeg_channels, self._sampling_rate)

    def read(self) -> dict:
        focus, relax, stress = self._scripted_base()
        band = self._band_metrics()

        if band is None:
            # Fallback while the buffer fills: scripted values + noise
            noise = lambda: random.uniform(-0.05, 0.05)
            return {
                "focus": _clamp(focus + noise()),
                "relax": _clamp(relax + noise()),
                "stress": _clamp(stress + noise()),
            }

        # The scripted phase dominates (demo dynamics); the signal-derived
        # metrics contribute the natural variation.
        blend = lambda base, measured: _clamp(0.65 * base + 0.35 * measured)
        return {
            "focus": blend(focus, band["focus"]),
            "relax": blend(relax, band["relax"]),
            "stress": blend(stress, band["stress"]),
        }

    def stop(self):
        board = getattr(self, "_board", None)
        if board is not None:
            board.stop_stream()
            board.release_session()


class BrainBitEEGSource(EEGSource):
    """
    Real BrainBit headband via the neurosdk2 SDK (pip package `pyneurosdk2`).

    BrainBit streams 4 channels (O1, O2, T3, T4) at a fixed 250 Hz. Samples
    arrive asynchronously through the `signalDataReceived` callback (on the
    SDK's own thread); we buffer the most recent WINDOW_SECONDS of each
    channel and, on every read(), run the same BrainFlow band-power pipeline
    used by the synthetic source to produce focus/relax/stress.

    Configuration (via constructor or environment variables):
      BRAINBIT_SERIAL       connect to a specific headband by serial number
      BRAINBIT_SCAN_SECONDS how long to scan for devices (default 10)
    """

    SAMPLING_RATE = 250          # BrainBit is fixed at 250 Hz
    WINDOW_SECONDS = 4           # how much recent signal each read() analyzes
    MIN_SECONDS = 2              # minimum buffered signal before real metrics
    WARMUP_SECONDS = 2.5         # pre-fill the buffer in start() so read() is ready
    LOW_BATTERY_PCT = 20

    _NEUTRAL = {"focus": 0.5, "relax": 0.5, "stress": 0.5}

    def __init__(self, serial_number: str | None = None, scan_seconds: float | None = None):
        self._serial = serial_number or os.environ.get("BRAINBIT_SERIAL") or None
        if scan_seconds is None:
            scan_seconds = float(os.environ.get("BRAINBIT_SCAN_SECONDS", "10"))
        self._scan_seconds = scan_seconds

        self._scanner = None
        self._sensor = None
        self._SensorCommand = None
        self._lock = threading.Lock()
        self._buffers = {ch: deque(maxlen=self.SAMPLING_RATE * self.WINDOW_SECONDS)
                         for ch in ("O1", "O2", "T3", "T4")}

    # --- setup ---

    def start(self):
        from neurosdk.scanner import Scanner
        from neurosdk.cmn_types import SensorFamily, SensorCommand

        self._SensorCommand = SensorCommand

        # Be tolerant of SDK version differences in the family enum
        families = [getattr(SensorFamily, name)
                    for name in ("LEBrainBit", "LEBrainBit2", "LEHeadband")
                    if hasattr(SensorFamily, name)]

        self._scanner = Scanner(families)
        print(f"Scanning for a BrainBit headband ({self._scan_seconds:.0f}s)...")
        self._scanner.start()
        time.sleep(self._scan_seconds)
        self._scanner.stop()

        found = self._scanner.sensors()
        if not found:
            raise RuntimeError(
                "No BrainBit headband found over Bluetooth. Make sure it is "
                "charged, powered on, and not already connected to another app."
            )

        info = self._pick_sensor(found)
        print(f"Connecting to BrainBit {getattr(info, 'SerialNumber', '?')} ...")
        # create_sensor() is blocking and connects; it raises on failure.
        self._sensor = self._scanner.create_sensor(info)

        self._log_device_info()
        self._sensor.signalDataReceived = self._on_signal
        self._sensor.exec_command(SensorCommand.StartSignal)

        # Give the buffer time to fill so the first read() already has data
        time.sleep(self.WARMUP_SECONDS)

    def _pick_sensor(self, found):
        if self._serial:
            for info in found:
                if str(getattr(info, "SerialNumber", "")) == str(self._serial):
                    return info
            seen = [getattr(f, "SerialNumber", "?") for f in found]
            raise RuntimeError(
                f"BrainBit with serial {self._serial} not found. Devices seen: {seen}"
            )
        if len(found) > 1:
            seen = [getattr(f, "SerialNumber", "?") for f in found]
            print(f"[Warning] Multiple BrainBit devices found {seen}; using the first. "
                  f"Set BRAINBIT_SERIAL to choose one.")
        return found[0]

    def _log_device_info(self):
        s = self._sensor
        try:
            battery = s.batt_power
            print(f"Connected: {s.name} (serial {s.serial_number}), battery {battery}%.")
            if battery is not None and battery <= self.LOW_BATTERY_PCT:
                print(f"[Warning] BrainBit battery is low ({battery}%); readings may be unreliable.")
        except Exception as e:
            print(f"Connected to BrainBit (device info unavailable: {type(e).__name__}).")

    # --- streaming ---

    def _on_signal(self, sensor, data):
        # Runs on the SDK's thread; keep it minimal and thread-safe.
        with self._lock:
            for pkt in data:
                self._buffers["O1"].append(pkt.O1)
                self._buffers["O2"].append(pkt.O2)
                self._buffers["T3"].append(pkt.T3)
                self._buffers["T4"].append(pkt.T4)

    def read(self) -> dict:
        import numpy as np

        with self._lock:
            channels = [list(self._buffers[ch]) for ch in ("O1", "O2", "T3", "T4")]

        n = min(len(c) for c in channels)
        if n < self.SAMPLING_RATE * self.MIN_SECONDS:
            # Not enough signal yet (just connected, or contact lost)
            return dict(self._NEUTRAL)

        # Trim every channel to the same length and build a (4, n) matrix
        data = np.array([c[-n:] for c in channels], dtype=float)
        metrics = compute_metrics_from_signal(data, [0, 1, 2, 3], self.SAMPLING_RATE)
        return metrics if metrics is not None else dict(self._NEUTRAL)

    # --- teardown ---

    def stop(self):
        sensor = self._sensor
        if sensor is not None:
            try:
                sensor.exec_command(self._SensorCommand.StopSignal)
            except Exception:
                pass
            try:
                sensor.signalDataReceived = None
            except Exception:
                pass
            try:
                sensor.disconnect()
            except Exception:
                pass
            self._sensor = None
        # Dropping the references triggers the SDK's native cleanup
        self._scanner = None


def get_eeg_source(name: str) -> EEGSource:
    sources = {"synthetic": SyntheticEEGSource, "brainbit": BrainBitEEGSource}
    if name not in sources:
        raise ValueError(f"Unknown EEG source: {name!r} (expected one of {list(sources)})")
    return sources[name]()
