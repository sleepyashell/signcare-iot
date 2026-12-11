"""Modul notifikasi Telegram Bot opsional untuk perawat yang sedang berkeliling bangsal."""

from __future__ import annotations

from typing import Any
import requests

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_ENABLED, LABEL_DISPLAY


def send_telegram_alert(
    call_payload: dict[str, Any],
    enabled: bool = TELEGRAM_ENABLED,
    bot_token: str = TELEGRAM_BOT_TOKEN,
    chat_id: str = TELEGRAM_CHAT_ID,
) -> tuple[bool, str]:
    """Kirim notifikasi Telegram tanpa pernah mengganggu alur utama dashboard."""
    if not enabled:
        return False, "Telegram tidak diaktifkan."
    if not bot_token or not chat_id:
        return False, "Token/Chat ID Telegram belum diisi di .env."

    bed_id = call_payload.get("bed_id", "Kasur-?")
    label = str(call_payload.get("label", ""))
    priority = str(call_payload.get("priority", "Biasa"))
    confidence = float(call_payload.get("confidence", 0.0))
    display_label = LABEL_DISPLAY.get(label, label)

    prefix = "[TOLONG / PRIORITAS TINGGI]" if priority == "Tinggi" else f"[{priority.upper()}]"
    text = (
        f"{prefix} SignCare Nurse Station\n"
        f"Kasur: {bed_id}\n"
        f"Kebutuhan: {display_label}\n"
        f"Confidence: {confidence:.0%}"
    )

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": text},
            timeout=5,
        )
        if resp.ok:
            return True, "Notifikasi Telegram terkirim."
        return False, f"Telegram error HTTP {resp.status_code}."
    except requests.RequestException as exc:
        return False, f"Gagal menghubungi Telegram: {exc}"
