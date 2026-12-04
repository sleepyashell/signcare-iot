"""Simulator event kasur untuk Mode Offline/Standalone Dashboard SignCare."""

from __future__ import annotations

import random
import time
from typing import Any

from config import LABEL_PRIORITY
from storage import record_call, upsert_bed_status


DEFAULT_BEDS = ("Kasur-1", "Kasur-2", "Kasur-3")


def simulate_call(
    bed_id: str,
    label: str,
    dark_room: bool = False,
) -> dict[str, Any]:
    """Bangkitkan payload panggilan realistis sesuai kontrak JSON PRD Section 5.2."""
    if label == "Darurat":
        confidence = round(random.uniform(0.92, 0.99), 2)
    else:
        confidence = round(random.uniform(0.84, 0.97), 2)

    distance_cm = round(random.uniform(28.0, 64.0), 1)
    ldr_raw = random.randint(600, 1400) if dark_room else random.randint(2200, 3400)
    led_assist = dark_room

    payload = {
        "bed_id": bed_id,
        "label": label,
        "priority": LABEL_PRIORITY.get(label, "Biasa"),
        "confidence": confidence,
        "distance_cm": distance_cm,
        "ldr_raw": ldr_raw,
        "led_assist": led_assist,
        "timestamp_ms": int(time.time() * 1000),
    }
    record_call(payload, source="simulasi")
    return payload


def simulate_bed_status(bed_id: str, online: bool = True, dark_room: bool = False) -> dict[str, Any]:
    """Simulasikan heartbeat online atau LWT offline dari node ESP32 DevKit."""
    payload = {
        "bed_id": bed_id,
        "online": online,
        "distance_cm": round(random.uniform(45.0, 75.0), 1) if online else None,
        "ldr_raw": random.randint(700, 1300) if dark_room else random.randint(2100, 3200),
        "led_assist": dark_room if online else False,
    }
    upsert_bed_status(payload, source="simulasi")
    return payload


def seed_demo_shift() -> None:
    """Isi beberapa event awal agar grafik dan ringkasan shift langsung terlihat saat demo."""
    for bed in DEFAULT_BEDS:
        simulate_bed_status(bed, online=True, dark_room=False)

    simulate_call("Kasur-3", "Minum", dark_room=False)
    simulate_call("Kasur-3", "Nyeri", dark_room=True)
    simulate_call("Kasur-1", "Toilet", dark_room=False)
