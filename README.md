# EEG Home Agent

An agent that perceives a person's mental state (EEG) and the physical state
of the home (temperature, light, noise), decides using a memory of its own
past actions, and acts on Home Assistant.

## 1. Start Home Assistant

```bash
docker compose up -d
```

Wait ~30s and open http://localhost:8123. Create your admin user.

You will see demo entities for light, cover, music, climate, plus two new
sensors: "Ambient light level" and "Noise level".

### 1.1 Access token
User (bottom left) > Security > Long-lived access tokens > Create token.

### 1.2 Note the real entity_ids
Settings > Devices & services > Entities. Find each demo entity and copy its
exact `entity_id`. Update them in `src/config.py` (the `ENTITIES`
dictionary) — the defaults I set are the typical ones for the demo
integration, but **verify yours**, they can vary depending on the Home
Assistant version.

## 2. Install dependencies

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## 3. Configure the environment

```bash
cp .env.example .env
```

Fill in `HA_TOKEN` and `GEMINI_API_KEY`.

### How to get the Gemini key (free, no credit card)
1. Go to https://aistudio.google.com with your Google account.
2. Click "Get API key" > create a new key.
3. Copy it into `.env` as `GEMINI_API_KEY=AIza...`.

The free tier has a requests-per-minute/day limit (it varies by model), but
with our `POLL_SECONDS = 8` (one call every 8 seconds) we stay well below
the limit unless you leave the agent running for many hours straight.

## 4. Run

```bash
cd src
python agent.py
```

Each cycle you will see in the console:
- The EEG and home state.
- The memory evaluating whether previous actions worked.
- The agent's decision (or "do_nothing") with its reason.

A `memory_log.json` is also generated in `src/` with the full history —
useful to show in the project write-up how the agent "learned" from its own
actions during the demo.

## Using the real BrainBit headband

By default the agent runs on a synthetic EEG source (`EEG_SOURCE=synthetic`)
so you can test everything without hardware. To switch to a real BrainBit
4-channel headband:

1. **Install the SDK** — it is already in `requirements.txt`
   (`pyneurosdk2`). If you removed it, reinstall: `pip install pyneurosdk2`.
2. **Power on and pair** — charge the headband, turn it on, and enable
   Bluetooth on the computer. Do **not** pair it in another app at the same
   time (only one connection is allowed).
3. **Test the connection first** — before running the whole agent, verify
   the headband on its own:
   ```bash
   cd src
   python check_brainbit.py
   ```
   It scans, connects, and prints 10 live focus/relax/stress readings. If the
   numbers move as you focus/relax (and are not stuck at 0.50), you're ready.
4. **Switch the agent over** — in `.env` set:
   ```
   EEG_SOURCE=brainbit
   # BRAINBIT_SERIAL=123456     # optional: pick a specific headband
   # BRAINBIT_SCAN_SECONDS=10   # optional: longer scan if pairing is slow
   ```
   Then run `python agent.py` as usual.

**How the metrics are computed:** BrainBit streams the 4 channels (O1, O2,
T3, T4) at 250 Hz. The agent buffers the last few seconds and runs the same
BrainFlow band-power pipeline used by the synthetic source
(`metrics_from_band_powers` in `eeg_source.py`) to derive focus/relax/stress
from the alpha/beta/theta/gamma bands. Because the metrics are band-power
*ratios*, they work identically whether the signal comes from the headband
or the simulator.

**Electrode contact matters:** with poor contact the buffer stays empty and
readings fall back to a neutral 0.50. Seat the electrodes firmly on the head
until `check_brainbit.py` shows varying values.

## Structure

```
eeg-home-agent/
├── docker-compose.yml
├── ha_config/configuration.yaml   # demo entities: light, cover, music, climate, sensors
├── requirements.txt
├── .env.example
└── src/
    ├── config.py                    # entity_ids and loop parameters
    ├── memory.py                     # recording and evaluation of past actions
    ├── agent.py                       # main loop
    ├── check_brainbit.py               # standalone BrainBit connection test
    ├── perception/
    │   ├── eeg_source.py               # synthetic/real EEG
    │   └── home_sensors.py               # temperature/light/noise (real via HA or synthetic)
    └── actuators/
        └── ha_client.py                    # read/write against Home Assistant
```

## Next steps
- [ ] Test the full loop with `EEG_SOURCE=synthetic` and watch `memory_log.json` grow.
- [ ] Tune `EVAL_DELAY_SECONDS` in `memory.py` based on how long a real effect takes to show.
- [x] Evaluation heuristics in `AgentMemory._evaluate`: stress delta is the primary verdict, with action-specific tiebreakers (temperature toward comfort for climate, focus for light/cover).
- [x] Connect the real BrainBit headband — implemented in `BrainBitEEGSource` (see "Using the real BrainBit headband" above). Verify with `check_brainbit.py`, then set `EEG_SOURCE=brainbit`.
