"""Konfigurasi utama Dashboard Nurse Station SignCare sesuai PRD.md."""

from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(*_args, **_kwargs) -> bool:  # type: ignore[misc]
        return False

# Muat .env dari root repository (jika ada)
ROOT_DIR = Path(__file__).resolve().parent.parent
DASHBOARD_DIR = Path(__file__).resolve().parent
LOGS_DIR = DASHBOARD_DIR / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT_DIR / ".env")

# --- Kontrak 6 Kelas Resmi (PRD Section 2 & 3.1) ---
VALID_LABELS: tuple[str, ...] = (
    "Netral",
    "Darurat",
    "Nyeri",
    "Minum",
    "Toilet",
    "Panggil_Perawat",
)

ACTIONABLE_LABELS: tuple[str, ...] = (
    "Darurat",
    "Nyeri",
    "Minum",
    "Toilet",
    "Panggil_Perawat",
)

LABEL_PRIORITY: dict[str, str] = {
    "Darurat": "Tinggi",
    "Nyeri": "Sedang",
    "Minum": "Biasa",
    "Toilet": "Biasa",
    "Panggil_Perawat": "Biasa",
}

PRIORITY_ORDER: dict[str, int] = {
    "Tinggi": 0,
    "Sedang": 1,
    "Biasa": 2,
}

LABEL_DISPLAY: dict[str, str] = {
    "Darurat": "DARURAT",
    "Nyeri": "Nyeri / Kesakitan",
    "Minum": "Minta Minum",
    "Toilet": "Bantuan Toilet",
    "Panggil_Perawat": "Panggil Perawat",
    "Netral": "Netral",
}

# --- Konfigurasi MQTT (PRD Section 5.2) ---
MQTT_BROKER: str = os.getenv("MQTT_BROKER", "broker.hivemq.com")
MQTT_PORT: int = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USE_TLS: bool = os.getenv("MQTT_USE_TLS", "false").lower() == "true"
MQTT_USERNAME: str = os.getenv("MQTT_USERNAME", "")
MQTT_PASSWORD: str = os.getenv("MQTT_PASSWORD", "")
MQTT_TOPIC_PREFIX: str = os.getenv("MQTT_TOPIC_PREFIX", "signcare/bed").rstrip("/")

# --- Konfigurasi LLM (PRD Section 7.2) ---
LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "none").lower()
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "llama3.2")

# --- Konfigurasi Telegram Opsional (PRD Section 7.1) ---
TELEGRAM_ENABLED: bool = os.getenv("TELEGRAM_ENABLED", "false").lower() == "true"
TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "")

# --- Database Lokal ---
DB_PATH: Path = LOGS_DIR / "signcare_nurse_station.db"
