"""
Centralized configuration. Adjust the entity_id values to match the ones you
see in your real Home Assistant (Settings > Devices & services > Entities).
"""

ENTITIES = {
    "light": "light.bed_light",
    "cover": "cover.hall_window",
    "media_player": "media_player.bedroom",
    "climate": "climate.hvac",
    "light_sensor": "sensor.ambient_light_level",
    "noise_sensor": "sensor.noise_level",
}

POLL_SECONDS = 8       # how often the full state is re-evaluated
MEMORY_WINDOW = 5      # how many past actions are shown to the model
