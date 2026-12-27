# Astra-Project

An AI agent that reads a person's focus and stress from brain signals (EEG), checks the room, and decides what to change through Home Assistant. This is the "EEG Home Agent" from [Alban Rrahmani's portfolio](https://alban-rrahmani.vercel.app/work/eeg-home-agent).

> By default it runs on simulated brain signals and Home Assistant's demo devices, so you can try it without a headband or a smart home. The code also supports a real BrainBit headband.

There's no live version, because it runs on your own computer. An interactive demo with simple fixed rules is on the [portfolio page](https://alban-rrahmani.vercel.app/work/eeg-home-agent).

## How it works

Every 8 seconds, the agent:

1. **Reads** focus, relaxation and stress, plus temperature, light and noise
2. **Checks** if its earlier actions helped
3. **Decides** with an OpenAI model: change the light, window cover, music or temperature, or do nothing
4. **Acts** through Home Assistant and remembers what it did

## Who built it

A team of six built it at ASTRA 2026, an Erasmus+ programme about AI agents in Bucharest.

## Built with

Python, OpenAI, Home Assistant, BrainFlow and Docker.

## Run it

Needs Docker, Python 3.10 or newer and an OpenAI API key. The agent calls the paid OpenAI API every 8 seconds, so stop it when you're done.

1. Run `docker compose up -d`, open http://localhost:8123 and create a user.
2. In Home Assistant, open your profile > Security and create a long-lived access token.
3. Install the packages:
   ```bash
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```
4. Put the token in `.env` as `HA_TOKEN`, and your OpenAI key as `OPENAI_API_KEY`.
5. Start the agent:
   ```bash
   cd src
   python agent.py
   ```

If a device isn't found, compare the names in `src/config.py` with Settings > Devices & services > Entities.

<details>
<summary>Using a real BrainBit headband</summary>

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

</details>

<details>
<summary>Files</summary>

| File | What it does |
|---|---|
| `src/agent.py` | The main loop and the AI's instructions |
| `src/memory.py` | Remembers actions and checks if they helped |
| `src/config.py` | Device names and timing |
| `src/perception/eeg_source.py` | Simulated and real brain signals |
| `src/perception/home_sensors.py` | Temperature, light and noise |
| `src/actuators/ha_client.py` | Talks to Home Assistant |
| `src/check_brainbit.py` | Tests the headband on its own |
| `ha_config/configuration.yaml` | Demo devices for Home Assistant |

</details>
