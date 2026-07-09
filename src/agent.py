"""
Main loop.

Each cycle:
1. PERCEIVE  -> read EEG (focus/relax/stress) + home sensors (temp/light/noise)
2. EVALUATE  -> check whether past actions (given enough time) worked
3. REASON    -> the LLM decides an action (or "do nothing") from perception + memory
4. ACT       -> the action is executed on Home Assistant
5. RECORD    -> it is saved to memory so it can be evaluated in a future cycle

Actions are GRANULAR (not fixed profiles): the model chooses the device AND
the exact value (e.g. "light at 35%"), which gives it much finer-grained
control than a simple predefined profile.
"""

import json
import os
import sys
import time

sys.path.append(os.path.dirname(__file__))

from dotenv import load_dotenv
from openai import OpenAI

from perception.eeg_source import get_eeg_source
from perception.home_sensors import get_home_sensors
from actuators.ha_client import HomeAssistantClient
from memory import AgentMemory
import config

load_dotenv()

MODEL = "gpt-4.1-mini"

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "adjust_light",
            "description": "Turns the light on/off and adjusts its brightness and color temperature.",
            "parameters": {
                "type": "object",
                "properties": {
                    "turn_on": {"type": "boolean"},
                    "brightness_pct": {"type": "integer", "description": "0-100"},
                    "color_temp_kelvin": {"type": "integer", "description": "2200 (warm) - 6500 (cool)"},
                    "reason": {"type": "string"},
                },
                "required": ["turn_on", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "adjust_cover",
            "description": "Moves the window cover to a specific position.",
            "parameters": {
                "type": "object",
                "properties": {
                    "position_pct": {"type": "integer", "description": "0=closed, 100=open"},
                    "reason": {"type": "string"},
                },
                "required": ["position_pct", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "adjust_music",
            "description": "Plays or pauses ambient music.",
            "parameters": {
                "type": "object",
                "properties": {
                    "play": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["play", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "adjust_climate",
            "description": "Changes the target temperature of the climate system.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_temperature": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": ["target_temperature", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "do_nothing",
            "description": "No intervention is needed this cycle.",
            "parameters": {
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": ["reason"],
            },
        },
    },
]

# Params the model MUST provide for each tool ("reason" is handled separately).
# The JSON schema already marks them as required, but the model can still
# omit them; without this check that would surface as a bare KeyError.
REQUIRED_PARAMS = {
    "adjust_light": ["turn_on"],
    "adjust_cover": ["position_pct"],
    "adjust_music": ["play"],
    "adjust_climate": ["target_temperature"],
    "do_nothing": [],
}

SYSTEM_PROMPT = """You are an agent that regulates the environment of a home
(light, window cover, music, climate) based on a person's mental state
(measured via EEG: focus/relax/stress, 0-1) and the physical state of the
home (temperature, ambient light, noise).

You do NOT know WHY the person is stressed or uncomfortable - you only
observe signals. Your job is to propose a reasonable intervention, or not
to intervene at all.

You have a memory of your recent actions, with their exact parameters and
whether they worked or not. USE IT:
- If an action was already tried recently and "did not work", do not repeat
  it identically; adjust the parameter (more intense) or try a different tool.
- If an action "worked", you can keep the current state and use do_nothing
  instead of pushing further.
- If the result was "neutral" and not much time has passed yet, give it more
  time before changing strategy.

Do not make more than one tool call per cycle. Be conservative: when in
doubt, do_nothing."""


def build_prompt(eeg_state: dict, home_state: dict, memory: AgentMemory) -> str:
    return f"""Mental state (EEG):
  focus={eeg_state['focus']:.2f}  relax={eeg_state['relax']:.2f}  stress={eeg_state['stress']:.2f}

Home state:
  temperature={home_state['temperature_c']:.1f}C  light={home_state['light_lux']:.0f}lx  noise={home_state['noise_db']:.0f}dB

Memory of recent actions:
{memory.summary_for_prompt(config.MEMORY_WINDOW)}

What do you do this cycle?"""


def execute_action(ha: HomeAssistantClient, tool_name: str, params: dict):
    if tool_name == "adjust_light":
        ha.set_light(
            config.ENTITIES["light"],
            on=params["turn_on"],
            brightness_pct=params.get("brightness_pct"),
            color_temp_kelvin=params.get("color_temp_kelvin"),
        )
    elif tool_name == "adjust_cover":
        ha.set_cover_position(config.ENTITIES["cover"], params["position_pct"])
    elif tool_name == "adjust_music":
        ha.set_media_player(config.ENTITIES["media_player"], params["play"])
    elif tool_name == "adjust_climate":
        ha.set_climate_temperature(config.ENTITIES["climate"], params["target_temperature"])
    elif tool_name == "do_nothing":
        pass  # no physical action
    else:
        print(f"[Warning] Unknown tool requested by the model: {tool_name}")


def wait_for_home_assistant(ha: HomeAssistantClient, max_attempts: int = 10):
    """Waits until Home Assistant responds before starting the loop.
    Prints the exact failure reason so it can be debugged."""
    import requests as _requests

    for attempt in range(1, max_attempts + 1):
        try:
            resp = _requests.get(f"{ha.base_url}/api/", headers=ha.headers, timeout=5)
            if resp.status_code == 200:
                print("Home Assistant ready.\n")
                return
            else:
                print(f"Attempt {attempt}/{max_attempts}: HTTP {resp.status_code} -> {resp.text[:200]}")
        except _requests.exceptions.RequestException as e:
            print(f"Attempt {attempt}/{max_attempts}: network exception -> {type(e).__name__}: {e}")

        time.sleep(3)

    raise RuntimeError(
        "Home Assistant did not respond correctly after several attempts. "
        "Check the details of each attempt printed above (HTTP code or exception)."
    )


def run():
    client = OpenAI()  # reads OPENAI_API_KEY from the environment automatically

    token = os.environ.get("HA_TOKEN", "")
    print(f"[Debug] HA_URL={os.environ.get('HA_URL')}  HA_TOKEN loaded: {'yes (' + str(len(token)) + ' characters)' if token else 'NO - empty or not found'}")

    ha = HomeAssistantClient(os.environ["HA_URL"], os.environ["HA_TOKEN"])

    wait_for_home_assistant(ha)

    eeg = get_eeg_source(os.environ.get("EEG_SOURCE", "synthetic"))
    home = get_home_sensors(
        os.environ.get("HOME_SENSORS_SOURCE", "home_assistant"),
        ha_client=ha,
        config=config.ENTITIES,
    )
    # Anchor the log next to this file so it does not depend on the CWD
    memory = AgentMemory(
        persist_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory_log.json")
    )

    eeg.start()
    print("Agent started. Ctrl+C to stop.\n")

    try:
        while True:
            # A transient failure (network blip, OpenAI rate limit, HA restart)
            # must not kill the agent: log it and try again next cycle.
            try:
                run_cycle(client, ha, eeg, home, memory)
            except Exception as e:
                print(f"[Error] Cycle failed: {type(e).__name__}: {e}")

            print()
            time.sleep(config.POLL_SECONDS)

    except KeyboardInterrupt:
        print("\nStopping agent...")
    finally:
        eeg.stop()


def run_cycle(client, ha, eeg, home, memory):
    eeg_state = eeg.read()
    home_state = home.read()
    perception = {**eeg_state, **home_state}

    print(f"[EEG]  focus={eeg_state['focus']:.2f} relax={eeg_state['relax']:.2f} stress={eeg_state['stress']:.2f}")
    print(f"[Home] temp={home_state['temperature_c']:.1f}C light={home_state['light_lux']:.0f}lx noise={home_state['noise_db']:.0f}dB")

    memory.evaluate_pending(perception)

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_prompt(eeg_state, home_state, memory)},
        ],
        tools=TOOLS,
        parallel_tool_calls=False,  # the agent acts at most once per cycle
    )

    message = response.choices[0].message
    tool_calls = message.tool_calls or []
    call = tool_calls[0] if tool_calls else None

    if call:
        name = call.function.name
        params = json.loads(call.function.arguments)
        reason = params.get("reason", "")
        print(f"[Agent] -> {name}({params}) | reason: {reason}")

        missing = [p for p in REQUIRED_PARAMS.get(name, []) if p not in params]
        if missing:
            print(f"[Warning] Model omitted required param(s) {missing} for tool '{name}' - skipping this action.")
            return

        execute_action(ha, name, params)
        memory.record(perception, name, params, reason)
    else:
        print(f"[Agent] -> no tool call. Text: {message.content}")


if __name__ == "__main__":
    run()
