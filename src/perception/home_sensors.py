"""
Home sensors: temperature, ambient light and noise.

They always return the same format:
    {"temperature_c": float, "light_lux": float, "noise_db": float}

Two implementations:
- HomeAssistantSensors: reads the REAL values from Home Assistant entities
  (temperature from the demo climate, light and noise from the random
  sensors we added in configuration.yaml). If the agent turns on a light or
  changes the climate, these sensors reflect the actual current state.
- SyntheticHomeSensors: generates values without needing Home Assistant to
  be running, useful for testing the agent logic in isolation.
"""

import random
import time
from abc import ABC, abstractmethod


def _to_float(value, default: float) -> float:
    """HA states can be 'unknown'/'unavailable' (e.g. during startup) or None."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class HomeSensors(ABC):
    @abstractmethod
    def read(self) -> dict: ...


class HomeAssistantSensors(HomeSensors):
    def __init__(self, ha_client, climate_entity: str, light_sensor_entity: str,
                 noise_sensor_entity: str):
        self._ha = ha_client
        self._climate_entity = climate_entity
        self._light_sensor_entity = light_sensor_entity
        self._noise_sensor_entity = noise_sensor_entity

    def read(self) -> dict:
        climate = self._ha.get_state(self._climate_entity)
        light = self._ha.get_state(self._light_sensor_entity)
        noise = self._ha.get_state(self._noise_sensor_entity)

        # The demo climate exposes the current temperature as an attribute, not as "state"
        temperature = climate["attributes"].get("current_temperature")

        return {
            "temperature_c": _to_float(temperature, 21.0),
            "light_lux": _to_float(light["state"], 400.0),
            "noise_db": _to_float(noise["state"], 45.0),
        }


class SyntheticHomeSensors(HomeSensors):
    def __init__(self):
        self._t0 = time.time()

    def read(self) -> dict:
        elapsed = time.time() - self._t0
        # Slow small drift + noise, without depending on Home Assistant
        temperature = 21 + 2 * (0.5 - abs(((elapsed / 120) % 1) - 0.5)) + random.uniform(-0.3, 0.3)
        light = 400 + random.uniform(-100, 100)
        noise = 45 + random.uniform(-10, 15)
        return {
            "temperature_c": round(temperature, 1),
            "light_lux": round(max(0, light), 0),
            "noise_db": round(max(0, noise), 0),
        }


def get_home_sensors(name: str, ha_client=None, config=None) -> HomeSensors:
    if name == "home_assistant":
        return HomeAssistantSensors(
            ha_client,
            climate_entity=config["climate"],
            light_sensor_entity=config["light_sensor"],
            noise_sensor_entity=config["noise_sensor"],
        )
    elif name == "synthetic":
        return SyntheticHomeSensors()
    else:
        raise ValueError(f"Unknown home sensor source: {name}")
