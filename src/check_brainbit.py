"""
Standalone BrainBit connection test.

Run this BEFORE the full agent to confirm the headband pairs, streams signal,
and produces sensible focus/relax/stress values — without needing Gemini or
Home Assistant configured.

    cd src
    python check_brainbit.py

Optional: set BRAINBIT_SERIAL in the environment (or .env) to target a
specific headband, and BRAINBIT_SCAN_SECONDS to change the scan duration.
"""

import os
import sys
import time

sys.path.append(os.path.dirname(__file__))

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from perception.eeg_source import BrainBitEEGSource


def main():
    eeg = BrainBitEEGSource()
    try:
        eeg.start()
    except Exception as e:
        print(f"\nCould not connect: {type(e).__name__}: {e}")
        print("Checklist: headband charged and on, Bluetooth enabled, not "
              "connected to another app, electrodes seated on the head.")
        return 1

    print("\nStreaming 10 readings (one per second). Wear the headband with "
          "good electrode contact:\n")
    try:
        for i in range(10):
            r = eeg.read()
            print(f"  {i + 1:2d}. focus={r['focus']:.2f}  relax={r['relax']:.2f}  stress={r['stress']:.2f}")
            time.sleep(1)
    finally:
        eeg.stop()

    print("\nDone. If the values vary as you focus/relax and are not stuck at "
          "0.50, the headband is ready for the agent (set EEG_SOURCE=brainbit).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
