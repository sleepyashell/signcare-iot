"""Modul notifikasi Telegram Bot opsional untuk perawat yang sedang berkeliling bangsal."""

from __future__ import annotations

import re
from typing import Any
import requests

from config import (
    LABEL_DISPLAY,
    ROOT_DIR,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    TELEGRAM_ENABLED,
)

# Pengaturan yang bisa diubah saat aplikasi berjalan (lewat halaman Koneksi)
_settings: dict[str, Any] = {
    "enabled": TELEGRAM_ENABLED,
    "bot_token": TELEGRAM_BOT_TOKEN,
    "chat_id": TELEGRAM_CHAT_ID,
}

ENV_PATH = ROOT_DIR / ".env"


def get_settings() -> dict[str, Any]:
    return dict(_settings)


def mask_token(token: str) -> str:
    if not token:
        return ""
    return token[:4] + "…" + token[-4:] if len(token) > 10 else "••••"


def _write_env(updates: dict[str, str]) -> None:
    """Simpan pengaturan ke .env supaya tidak hilang saat aplikasi dijalankan ulang."""
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    remaining = dict(updates)
    for i, line in enumerate(lines):
        m = re.match(r"^\s*([A-Z_]+)\s*=", line)
        if m and m.group(1) in remaining:
            lines[i] = f"{m.group(1)}={remaining.pop(m.group(1))}"
    for key, value in remaining.items():
        lines.append(f"{key}={value}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def save_settings(enabled: bool, bot_token: str | None, chat_id: str | None) -> None:
    _settings["enabled"] = bool(enabled)
    if bot_token:
        _settings["bot_token"] = bot_token.strip()
    if chat_id is not None:
        _settings["chat_id"] = chat_id.strip()
    _write_env(
        {
            "TELEGRAM_ENABLED": "true" if _settings["enabled"] else "false",
            "TELEGRAM_BOT_TOKEN": _settings["bot_token"],
            "TELEGRAM_CHAT_ID": _settings["chat_id"],
        }
    )


def get_bot_link(bot_token: str | None = None) -> tuple[str | None, int, str]:
    """Ambil link t.me bot dan penanda pesan terakhir (agar hanya Start yang baru yang dihitung)."""
    token = (bot_token or _settings["bot_token"]).strip()
    if not token:
        return None, 0, "Token bot belum diisi."
    try:
        me = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=8)
        if me.status_code == 401:
            return None, 0, "Token bot tidak valid."
        username = me.json()["result"]["username"]
        ups = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=8).json().get("result", [])
        last_id = max((u.get("update_id", 0) for u in ups), default=0)
        return f"https://t.me/{username}?start=signcare", last_id, "OK"
    except (requests.RequestException, KeyError, ValueError) as exc:
        return None, 0, f"Gagal menghubungi Telegram: {exc}"


def detect_chat_id(bot_token: str | None = None, after_update_id: int = 0) -> tuple[str | None, str]:
    """Cari Chat ID dari pesan terakhir yang dikirim ke bot."""
    token = (bot_token or _settings["bot_token"]).strip()
    if not token:
        return None, "Token bot belum diisi."
    try:
        resp = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=8)
        if resp.status_code == 401:
            return None, "Token bot tidak valid."
        for update in reversed(resp.json().get("result", [])):
            if update.get("update_id", 0) <= after_update_id:
                continue
            chat = (update.get("message") or {}).get("chat") or {}
            if chat.get("id") is not None:
                return str(chat["id"]), "Chat ID ditemukan."
        return None, "Belum ada pesan. Buka bot di Telegram, tekan Start, lalu coba lagi."
    except requests.RequestException as exc:
        return None, f"Gagal menghubungi Telegram: {exc}"


def send_telegram_text(text: str) -> tuple[bool, str]:
    token, chat_id = _settings["bot_token"], _settings["chat_id"]
    if not token or not chat_id:
        return False, "Token atau Chat ID Telegram belum diisi."
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=5,
        )
        if resp.ok:
            return True, "Notifikasi Telegram terkirim."
        return False, f"Telegram error HTTP {resp.status_code}."
    except requests.RequestException as exc:
        return False, f"Gagal menghubungi Telegram: {exc}"


def send_telegram_alert(call_payload: dict[str, Any]) -> tuple[bool, str]:
    """Kirim notifikasi Telegram tanpa pernah mengganggu alur utama dashboard."""
    if not _settings["enabled"]:
        return False, "Telegram tidak diaktifkan."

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
    return send_telegram_text(text)
