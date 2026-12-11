"""SignCare Nurse Station — Custom Web Dashboard (Flask).

Menggunakan kembali seluruh modul backend di `dashboard/` (storage, mqtt_client,
simulator, telegram_alert, llm_service) dengan UI web modern tanpa Streamlit.

Jalankan dari root repo:
    python dashboard/web_app.py
"""

from __future__ import annotations

import io
import math
import sys
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

DASHBOARD_DIR = Path(__file__).resolve().parent
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

from config import (
    ACTIONABLE_LABELS,
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LABEL_DISPLAY,
    LLM_PROVIDER,
    MQTT_BROKER,
    MQTT_PORT,
    MQTT_TOPIC_PREFIX,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    TELEGRAM_ENABLED,
)
from llm_service import generate_shift_summary
from mqtt_client import SignCareMQTTClient
from simulator import DEFAULT_BEDS, seed_demo_shift, simulate_bed_status, simulate_call
from telegram_alert import (
    detect_chat_id,
    get_bot_link,
    get_settings as get_telegram_settings,
    mask_token,
    save_settings as save_telegram_settings,
    send_telegram_text,
)
from storage import (
    acknowledge_bed_calls,
    clear_all_logs,
    get_active_calls,
    get_all_calls_df,
    get_bed_statuses,
    get_latest_call_id,
    init_db,
)

app = Flask(
    __name__,
    template_folder=str(DASHBOARD_DIR / "templates"),
    static_folder=str(DASHBOARD_DIR / "static"),
)

init_db()
mqtt_manager = SignCareMQTTClient()

# State operasional server-side ringan
_app_state: dict[str, Any] = {
    "sim_mode": True,
    "last_oled_preview": "",
}


def _clean_record(rec: dict[str, Any]) -> dict[str, Any]:
    """Pastikan nilai NaN/None aman untuk JSON."""
    cleaned: dict[str, Any] = {}
    for k, v in rec.items():
        if isinstance(v, float) and math.isnan(v):
            cleaned[k] = None
        else:
            cleaned[k] = v
    return cleaned


@app.route("/")
def index() -> str:
    return render_template("index.html")


@app.route("/api/state", methods=["GET"])
def api_state() -> Response:
    active_calls = [_clean_record(c) for c in get_active_calls()]
    bed_statuses = [_clean_record(b) for b in get_bed_statuses()]
    df_all = get_all_calls_df()
    latest_id = get_latest_call_id()

    if df_all.empty:
        all_calls: list[dict[str, Any]] = []
        label_counts: dict[str, int] = {}
        bed_counts: dict[str, int] = {}
        priority_counts: dict[str, int] = {"Tinggi": 0, "Sedang": 0, "Biasa": 0}
        avg_confidence = 0.0
    else:
        all_calls = [_clean_record(r) for r in df_all.head(150).to_dict(orient="records")]
        label_counts = {str(k): int(v) for k, v in df_all["label"].value_counts().items()}
        bed_counts = {str(k): int(v) for k, v in df_all["bed_id"].value_counts().items()}
        prio_vc = df_all["priority"].value_counts()
        priority_counts = {
            "Tinggi": int(prio_vc.get("Tinggi", 0)),
            "Sedang": int(prio_vc.get("Sedang", 0)),
            "Biasa": int(prio_vc.get("Biasa", 0)),
        }
        avg_confidence = float(df_all["confidence"].dropna().mean()) if not df_all["confidence"].dropna().empty else 0.0

    recent_series = [
        {
            "priority": str(c.get("priority", "Biasa")),
            "confidence": float(c.get("confidence") or 0.85),
        }
        for c in reversed(all_calls[:16])
    ]

    # Hitung statistik ringkas untuk KPI & micro-charts
    darurat_aktif = sum(1 for c in active_calls if c.get("priority") == "Tinggi")
    online_beds = sum(1 for b in bed_statuses if b.get("online"))

    return jsonify(
        {
            "sim_mode": _app_state["sim_mode"],
            "last_oled_preview": _app_state["last_oled_preview"],
            "latest_call_id": latest_id,
            "config": {
                "beds": list(DEFAULT_BEDS),
                "actionable_labels": list(ACTIONABLE_LABELS),
                "label_display": LABEL_DISPLAY,
                "telegram_enabled": bool(get_telegram_settings()["enabled"]),
                "llm_provider": LLM_PROVIDER,
                "gemini_model": GEMINI_MODEL,
                "ollama_model": OLLAMA_MODEL,
            },
            "mqtt": {
                "connected": mqtt_manager.connected,
                "broker": mqtt_manager.broker or MQTT_BROKER,
                "port": int(mqtt_manager.port or MQTT_PORT),
                "topic_prefix": mqtt_manager.topic_prefix or MQTT_TOPIC_PREFIX,
                "last_error": mqtt_manager.last_error,
            },
            "kpis": {
                "active_count": len(active_calls),
                "darurat_aktif": darurat_aktif,
                "online_beds": online_beds,
                "total_beds": len(bed_statuses),
                "total_calls": len(df_all),
                "avg_confidence": round(avg_confidence * 100, 1),
            },
            "charts": {
                "label_counts": label_counts,
                "bed_counts": bed_counts,
                "priority_counts": priority_counts,
                "recent_series": recent_series,
            },
            "active_calls": active_calls,
            "bed_statuses": bed_statuses,
            "history": all_calls,
        }
    )


@app.route("/api/mode", methods=["POST"])
def api_mode() -> Response:
    data = request.get_json(silent=True) or {}
    if "sim_mode" in data:
        _app_state["sim_mode"] = bool(data["sim_mode"])
    return jsonify({"ok": True, "sim_mode": _app_state["sim_mode"]})


@app.route("/api/simulate/call", methods=["POST"])
def api_simulate_call() -> Response:
    data = request.get_json(silent=True) or {}
    bed_id = str(data.get("bed_id") or "Kasur-3")
    label = str(data.get("label") or "Toilet")
    dark_room = bool(data.get("dark_room", False))
    call_id = simulate_call(bed_id, label, dark_room=dark_room)
    return jsonify({"ok": True, "call_id": call_id, "message": f"Panggilan simulasi {label} dari {bed_id} dikirim."})


@app.route("/api/simulate/status", methods=["POST"])
def api_simulate_status() -> Response:
    data = request.get_json(silent=True) or {}
    bed_id = str(data.get("bed_id") or "Kasur-3")
    online = bool(data.get("online", True))
    dark_room = bool(data.get("dark_room", False))
    simulate_bed_status(bed_id, online=online, dark_room=dark_room)
    status_txt = "ONLINE" if online else "TERPUTUS"
    return jsonify({"ok": True, "message": f"Status {bed_id} diubah ke {status_txt}."})


@app.route("/api/simulate/seed", methods=["POST"])
def api_simulate_seed() -> Response:
    seed_demo_shift()
    return jsonify({"ok": True, "message": "Data demo shift berhasil diisi."})


@app.route("/api/ack", methods=["POST"])
def api_ack() -> Response:
    data = request.get_json(silent=True) or {}
    bed_id = str(data.get("bed_id") or "")
    call_id = data.get("call_id")
    if not bed_id:
        return jsonify({"ok": False, "message": "bed_id wajib diisi."}), 400

    if _app_state["sim_mode"]:
        acknowledge_bed_calls(bed_id, call_id=call_id)
        ok = True
        msg = f"Balasan 'Menuju' dikirim ke {bed_id} (Simulasi)."
    else:
        ok, msg = mqtt_manager.publish_ack(bed_id, call_id=call_id)

    _app_state["last_oled_preview"] = f"[{bed_id} OLED 0.96\"]\nPerawat sedang menuju"
    return jsonify({"ok": ok, "message": msg, "oled_preview": _app_state["last_oled_preview"]})


@app.route("/api/mqtt/connect", methods=["POST"])
def api_mqtt_connect() -> Response:
    data = request.get_json(silent=True) or {}
    broker = str(data.get("broker") or MQTT_BROKER)
    port = int(data.get("port") or MQTT_PORT)
    topic_prefix = str(data.get("topic_prefix") or MQTT_TOPIC_PREFIX)
    ok, msg = mqtt_manager.connect(broker=broker, port=port, topic_prefix=topic_prefix)
    if ok:
        _app_state["sim_mode"] = False
    return jsonify({"ok": ok, "message": msg, "connected": mqtt_manager.connected})


@app.route("/api/mqtt/disconnect", methods=["POST"])
def api_mqtt_disconnect() -> Response:
    mqtt_manager.disconnect()
    return jsonify({"ok": True, "message": "Koneksi MQTT diputus.", "connected": False})


@app.route("/api/telegram", methods=["GET"])
def api_telegram_get() -> Response:
    s = get_telegram_settings()
    return jsonify(
        {
            "enabled": bool(s["enabled"]),
            "has_token": bool(s["bot_token"]),
            "token_masked": mask_token(s["bot_token"]),
            "chat_id": s["chat_id"],
        }
    )


@app.route("/api/telegram/save", methods=["POST"])
def api_telegram_save() -> Response:
    data = request.get_json(silent=True) or {}
    save_telegram_settings(
        enabled=bool(data.get("enabled", False)),
        bot_token=str(data.get("bot_token") or ""),
        chat_id=str(data["chat_id"]) if data.get("chat_id") else None,
    )
    return jsonify({"ok": True, "message": "Pengaturan Telegram disimpan."})


@app.route("/api/telegram/detect", methods=["POST"])
def api_telegram_detect() -> Response:
    data = request.get_json(silent=True) or {}
    chat_id, msg = detect_chat_id(str(data.get("bot_token") or "") or None)
    return jsonify({"ok": chat_id is not None, "chat_id": chat_id, "message": msg})


@app.route("/api/telegram/link", methods=["POST"])
def api_telegram_link() -> Response:
    data = request.get_json(silent=True) or {}
    token = str(data.get("bot_token") or "").strip()
    if token:
        save_telegram_settings(enabled=bool(get_telegram_settings()["enabled"]), bot_token=token, chat_id=None)
    url, last_id, msg = get_bot_link()
    return jsonify({"ok": url is not None, "url": url, "after_update_id": last_id, "message": msg})


@app.route("/api/telegram/confirm", methods=["POST"])
def api_telegram_confirm() -> Response:
    """Cek apakah user sudah menekan Start di bot; jika ya, simpan Chat ID & aktifkan."""
    data = request.get_json(silent=True) or {}
    chat_id, msg = detect_chat_id(None, int(data.get("after_update_id") or 0))
    if chat_id is None:
        return jsonify({"ok": False, "message": msg})
    save_telegram_settings(enabled=True, bot_token=None, chat_id=chat_id)
    send_telegram_text("SignCare tersambung. Notifikasi panggilan pasien akan dikirim ke sini.")
    return jsonify({"ok": True, "chat_id": chat_id, "message": "Telegram berhasil tersambung."})


@app.route("/api/telegram/test", methods=["POST"])
def api_telegram_test() -> Response:
    ok, msg = send_telegram_text("Tes dari SignCare: Telegram sudah tersambung.")
    return jsonify({"ok": ok, "message": msg})


@app.route("/api/reset", methods=["POST"])
def api_reset() -> Response:
    clear_all_logs()
    _app_state["last_oled_preview"] = ""
    return jsonify({"ok": True, "message": "Seluruh log shift berhasil direset."})


@app.route("/api/llm/summary", methods=["POST"])
def api_llm_summary() -> Response:
    data = request.get_json(silent=True) or {}
    provider = str(data.get("provider") or LLM_PROVIDER or "none")
    question = str(data.get("question") or "").strip() or None
    df_all = get_all_calls_df()
    summary_text, exec_mode = generate_shift_summary(
        df=df_all,
        question=question,
        provider=provider,
        gemini_api_key=GEMINI_API_KEY,
        gemini_model=GEMINI_MODEL,
        ollama_base_url=OLLAMA_BASE_URL,
        ollama_model=OLLAMA_MODEL,
    )
    return jsonify({"ok": True, "summary": summary_text, "exec_mode": exec_mode})


@app.route("/api/export.csv", methods=["GET"])
def api_export_csv() -> Response:
    df_all = get_all_calls_df()
    display_cols = [
        "received_at",
        "bed_id",
        "label",
        "priority",
        "confidence",
        "distance_cm",
        "ldr_raw",
        "led_assist",
        "status",
        "acked_at",
        "source",
    ]
    if df_all.empty:
        csv_data = ",".join(display_cols) + "\n"
    else:
        buf = io.StringIO()
        df_all[display_cols].to_csv(buf, index=False)
        csv_data = buf.getvalue()

    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=signcare_shift_log.csv"},
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5050, debug=True)
