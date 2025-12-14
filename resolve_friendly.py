from typing import Dict

# friendly: (allowed sensor types in priority order, keywords)
FRIENDLY_MAP = {
    "Temperatura Liquido": (["temperature"], ["liquid", "coolant", "water"]),
    "Temperatura CPU": (["temperature"], ["cpu"]),
    "Temperatura GPU": (["temperature"], ["gpu"]),
    "Carico CPU": (["load"], ["cpu"]),
    "Carico GPU": (["load"], ["gpu"]),
    "Velocità Clock CPU": (["clock"], ["cpu"]),
    "Velocità Clock GPU": (["clock"], ["gpu"]),
    "Consumo GPU": (["power"], ["gpu"]),
    "RAM Utilizzata": (["data"], ["memory", "ram", "used"]),
    "GPU Memoria Dedicata": (["data", "load"], ["memory", "dedicated", "vram"]),
}

# Explicit identifier hints for stability
ID_HINTS = {
    "Carico CPU": "/intelcpu/0/load/0",
    "Consumo GPU": "/nvidiagpu/0/power/0",
    "RAM Utilizzata": "/ram/data/0",
    "GPU Memoria Dedicata": "/nvidiagpu/0/load/4",
}


def resolve_friendly_sensor_id(label: str, snapshot: Dict[str, Dict]) -> str:
    """
    Try to map a friendly name to the first matching sensor id in the snapshot.
    """
    # Prefer explicit hints when present in snapshot
    if label in ID_HINTS:
        hint = ID_HINTS[label]
        if hint in snapshot and snapshot[hint].get("value") is not None:
            return hint
    entry = FRIENDLY_MAP.get(label)
    if not entry:
        return ""
    target_types, keywords = entry
    # Prioritize target types in order
    for desired in target_types:
        for sid, meta in snapshot.items():
            stype = meta.get("type", "").lower()
            name = meta.get("name", "").lower()
            if stype != desired:
                continue
            if any(k in name for k in keywords):
                if meta.get("value") is not None:
                    return sid
    if label == "Utilizzo RAM":
        # fallback to psutil virtual memory
        return "psutil_ram"
    return ""
