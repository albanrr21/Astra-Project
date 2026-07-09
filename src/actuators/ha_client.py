"""
Client for the Home Assistant REST API.
Documentation: https://developers.home-assistant.io/docs/api/rest/

Two kinds of operation:
- READ (get_state): for temperature/light/noise sensors, and to check the
  current state of an actuator before/after an action.
- WRITE (call_service): to execute actions on lights, covers, climate or
  music.

Works the same with demo entities and with real devices — it is the
standard Home Assistant API in both cases.
"""

import requests


class HomeAssistantClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    # --- Read ---

    def get_state(self, entity_id: str) -> dict:
        url = f"{self.base_url}/api/states/{entity_id}"
        resp = requests.get(url, headers=self.headers, timeout=15)
        resp.raise_for_status()
        return resp.json()  # {"state": "...", "attributes": {...}, ...}

    # --- Write ---

    def call_service(self, domain: str, service: str, entity_id: str, **extra_data):
        url = f"{self.base_url}/api/services/{domain}/{service}"
        payload = {"entity_id": entity_id, **extra_data}
        resp = requests.post(url, headers=self.headers, json=payload, timeout=15)
        resp.raise_for_status()
        return resp.json()

    def set_light(self, entity_id: str, on: bool, brightness_pct: int | None = None,
                   color_temp_kelvin: int | None = None):
        service = "turn_on" if on else "turn_off"
        extra = {}
        if on and brightness_pct is not None:
            extra["brightness_pct"] = brightness_pct
        if on and color_temp_kelvin is not None:
            extra["color_temp_kelvin"] = color_temp_kelvin
        return self.call_service("light", service, entity_id, **extra)

    def set_cover_position(self, entity_id: str, position_pct: int):
        return self.call_service("cover", "set_cover_position", entity_id, position=position_pct)

    def set_media_player(self, entity_id: str, playing: bool):
        service = "media_play" if playing else "media_pause"
        return self.call_service("media_player", service, entity_id)

    def set_climate_temperature(self, entity_id: str, temperature: float):
        return self.call_service("climate", "set_temperature", entity_id, temperature=temperature)
