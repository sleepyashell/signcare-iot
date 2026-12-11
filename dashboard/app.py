"""SignCare Nurse Station — Dashboard Streamlit (PRD Section 7).

Jalankan dari root repo:
    streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Pastikan modul di folder dashboard/ dapat diimpor dari mana saja
DASHBOARD_DIR = Path(__file__).resolve().parent
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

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
from storage import (
    acknowledge_bed_calls,
    clear_all_logs,
    get_active_calls,
    get_all_calls_df,
    get_bed_statuses,
    get_latest_call_id,
    init_db,
)

# --- Konfigurasi Halaman ---
st.set_page_config(
    page_title="SignCare — Nurse Station",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)

init_db()

# --- Custom CSS untuk Kartu Prioritas & Keterbacaan Bangsal ---
st.markdown(
    """
    <style>
    .priority-card {
        border-radius: 12px;
        padding: 16px 18px;
        margin-bottom: 12px;
        border-left: 6px solid #2563eb;
        background-color: #f8fafc;
        color: #0f172a;
    }
    .priority-tinggi {
        border-left-color: #dc2626 !important;
        background-color: #fef2f2 !important;
    }
    .priority-sedang {
        border-left-color: #d97706 !important;
        background-color: #fffbeb !important;
    }
    .priority-biasa {
        border-left-color: #0284c7 !important;
        background-color: #f0f9ff !important;
    }
    .badge {
        display: inline-block;
        padding: 2px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.03em;
    }
    .badge-tinggi { background: #dc2626; color: #ffffff; }
    .badge-sedang { background: #d97706; color: #ffffff; }
    .badge-biasa  { background: #0284c7; color: #ffffff; }
    .badge-online { background: #16a34a; color: #ffffff; }
    .badge-offline { background: #64748b; color: #ffffff; }
    .sensor-meta {
        font-size: 0.85rem;
        color: #475569;
        margin-top: 6px;
    }
    .oled-preview {
        background: #020617;
        color: #38bdf8;
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        border: 2px solid #334155;
        border-radius: 8px;
        padding: 10px 14px;
        font-size: 0.85rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def get_mqtt_manager() -> SignCareMQTTClient:
    return SignCareMQTTClient()


def play_alert_sound(priority: str) -> None:
    """Bunyikan notifikasi Web Audio API di browser nurse station (tanpa membangunkan bangsal)."""
    if priority == "Tinggi":
        notes = "[[980, 0.18], [0, 0.08], [980, 0.18], [0, 0.08], [1180, 0.28]]"
    elif priority == "Sedang":
        notes = "[[720, 0.16], [0, 0.09], [860, 0.22]]"
    else:
        notes = "[[587, 0.18]]"

    html = f"""
    <script>
    (function() {{
        try {{
            const AudioCtx = window.AudioContext || window.webkitAudioContext;
            if (!AudioCtx) return;
            const ctx = new AudioCtx();
            const seq = {notes};
            let t = ctx.currentTime + 0.02;
            for (const [freq, dur] of seq) {{
                if (freq > 0) {{
                    const osc = ctx.createOscillator();
                    const gain = ctx.createGain();
                    osc.type = "{priority}" === "Tinggi" ? "square" : "sine";
                    osc.frequency.setValueAtTime(freq, t);
                    gain.gain.setValueAtTime(0.14, t);
                    gain.gain.exponentialRampToValueAtTime(0.001, t + dur);
                    osc.connect(gain);
                    gain.connect(ctx.destination);
                    osc.start(t);
                    osc.stop(t + dur);
                }}
                t += dur;
            }}
        }} catch (e) {{}}
    }})();
    </script>
    """
    components.html(html, height=0, width=0)


# --- Session State ---
if "sim_mode" not in st.session_state:
    st.session_state.sim_mode = True
if "audio_enabled" not in st.session_state:
    st.session_state.audio_enabled = True
if "last_alerted_call_id" not in st.session_state:
    st.session_state.last_alerted_call_id = get_latest_call_id()
if "last_ack_feedback" not in st.session_state:
    st.session_state.last_ack_feedback = ""
if "last_oled_preview" not in st.session_state:
    st.session_state.last_oled_preview = ""

mqtt_manager = get_mqtt_manager()

# --- Sidebar: Mode Operasi, MQTT, Simulator, & Pengaturan ---
with st.sidebar:
    st.title("🏥 SignCare")
    st.caption("Nurse Station — Edge AI Vision & IoT")

    st.session_state.sim_mode = st.toggle(
        "Mode Simulasi (Offline / Tanpa ESP32)",
        value=st.session_state.sim_mode,
        help="Aktifkan untuk menguji UI, alert suara, log shift, dan ringkasan LLM tanpa perangkat ESP32 atau broker MQTT.",
    )

    st.session_state.audio_enabled = st.toggle(
        "Alert Suara Browser",
        value=st.session_state.audio_enabled,
        help="Membunyikan notifikasi audio di laptop/monitor perawat saat panggilan masuk.",
    )

    if st.button("Tes Suara Alert", use_container_width=True):
        play_alert_sound("Sedang")

    st.divider()

    if st.session_state.sim_mode:
        st.subheader("Panel Simulator Kasur")
        sim_bed = st.selectbox("Pilih Kasur", options=list(DEFAULT_BEDS), index=2)
        sim_label = st.selectbox(
            "Pose Isyarat Pasien",
            options=list(ACTIONABLE_LABELS),
            format_func=lambda x: f"{LABEL_DISPLAY[x]} ({x})",
        )
        sim_dark = st.checkbox("Simulasikan Ruang Gelap (LED Hangat ON)", value=False)

        if st.button("Kirim Panggilan Simulasi", type="primary", use_container_width=True):
            simulate_call(sim_bed, sim_label, dark_room=sim_dark)
            st.rerun()

        col_s1, col_s2 = st.columns(2)
        with col_s1:
            if st.button("Set Online", use_container_width=True):
                simulate_bed_status(sim_bed, online=True, dark_room=sim_dark)
                st.rerun()
        with col_s2:
            if st.button("Simulasi Putus", use_container_width=True):
                simulate_bed_status(sim_bed, online=False, dark_room=sim_dark)
                st.rerun()

        if st.button("Isi Data Demo Shift", use_container_width=True):
            seed_demo_shift()
            st.rerun()
    else:
        st.subheader("Koneksi MQTT Online")
        broker_in = st.text_input("Broker", value=mqtt_manager.broker or MQTT_BROKER)
        port_in = st.number_input("Port", min_value=1, max_value=65535, value=int(mqtt_manager.port or MQTT_PORT))
        prefix_in = st.text_input("Prefix Topik", value=mqtt_manager.topic_prefix or MQTT_TOPIC_PREFIX)

        c1, c2 = st.columns(2)
        with c1:
            if st.button("Hubungkan", type="primary", use_container_width=True):
                ok, msg = mqtt_manager.connect(broker=broker_in, port=int(port_in), topic_prefix=prefix_in)
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)
        with c2:
            if st.button("Putuskan", use_container_width=True):
                mqtt_manager.disconnect()
                st.info("Koneksi MQTT diputus.")

        if mqtt_manager.connected:
            st.success(f"Terhubung ke `{mqtt_manager.broker}`")
            st.caption(f"Subscribe: `{mqtt_manager.topic_prefix}/+/call` & `status`")
        else:
            st.warning("MQTT belum terhubung.")
            if mqtt_manager.last_error:
                st.caption(f"Info: {mqtt_manager.last_error}")

    st.divider()
    st.caption(
        f"Telegram Alert: **{'Aktif' if TELEGRAM_ENABLED else 'Nonaktif'}**  \n"
        f"LLM Provider: **{LLM_PROVIDER.upper()}**"
    )
    if st.button("Reset Log Shift", use_container_width=True):
        clear_all_logs()
        st.session_state.last_alerted_call_id = 0
        st.session_state.last_ack_feedback = ""
        st.session_state.last_oled_preview = ""
        st.rerun()


# --- Header Utama ---
header_left, header_right = st.columns([3, 1])
with header_left:
    st.title("SignCare — Dashboard Nurse Station")
    mode_badge = "Mode Simulasi (Standalone)" if st.session_state.sim_mode else (
        "MQTT Live (Terhubung)" if mqtt_manager.connected else "MQTT Live (Menunggu Koneksi)"
    )
    st.caption(
        f"Pelengkap bel pasien bangsal rawat inap untuk pasien Tuli (4 kelas statis Edge AI) • **{mode_badge}**"
    )
with header_right:
    if st.button("Refresh Data", use_container_width=True):
        st.rerun()

if st.session_state.last_ack_feedback:
    st.toast(st.session_state.last_ack_feedback, icon="✅")
    st.session_state.last_ack_feedback = ""


def _render_live_monitor() -> None:
    active_calls = get_active_calls()
    bed_statuses = get_bed_statuses()
    df_all = get_all_calls_df()

    # Cek apakah ada panggilan baru untuk memicu suara alert otomatis
    latest_id = get_latest_call_id()
    if latest_id > st.session_state.last_alerted_call_id:
        st.session_state.last_alerted_call_id = latest_id
        if st.session_state.audio_enabled and active_calls:
            newest = max(active_calls, key=lambda c: c["id"])
            play_alert_sound(str(newest["priority"]))

    # --- KPI Ringkas ---
    darurat_aktif = sum(1 for c in active_calls if c["priority"] == "Tinggi")
    online_beds = sum(1 for b in bed_statuses if b["online"])
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Panggilan Menunggu", len(active_calls))
    k2.metric("TOLONG Aktif", darurat_aktif)
    k3.metric("Kasur Online", f"{online_beds} / {len(bed_statuses)}")
    k4.metric("Total Panggilan Shift", len(df_all))

    # --- Banner Darurat jika ada ---
    if darurat_aktif > 0:
        urgent_beds = ", ".join(sorted({c["bed_id"] for c in active_calls if c["priority"] == "Tinggi"}))
        st.error(f"PERHATIAN TOLONG (PRIORITAS TINGGI): Segera datangi **{urgent_beds}**!")

    # --- Tabs Utama ---
    tab_monitor, tab_history, tab_llm = st.tabs(
        ["Monitor Kasur Real-Time", "Riwayat & Grafik Shift", "Ringkasan Shift (LLM)"]
    )

    with tab_monitor:
        col_calls, col_beds = st.columns([1.65, 1.0])

        with col_calls:
            st.subheader("Antrean Panggilan Pasien")
            if not active_calls:
                st.info("Tidak ada panggilan yang menunggu. Gunakan Panel Simulator di kiri atau sambungkan ESP32 via MQTT.")
            else:
                for call in active_calls:
                    prio = str(call["priority"])
                    prio_cls = (
                        "priority-tinggi" if prio == "Tinggi"
                        else "priority-sedang" if prio == "Sedang"
                        else "priority-biasa"
                    )
                    badge_cls = (
                        "badge-tinggi" if prio == "Tinggi"
                        else "badge-sedang" if prio == "Sedang"
                        else "badge-biasa"
                    )
                    lbl_disp = LABEL_DISPLAY.get(call["label"], call["label"])
                    dist_txt = f"{call['distance_cm']:.1f} cm" if call["distance_cm"] is not None else "-"
                    ldr_txt = str(call["ldr_raw"]) if call["ldr_raw"] is not None else "-"
                    led_txt = "ON (Gelap)" if call["led_assist"] else "OFF"
                    jam = str(call["received_at"])[11:19]

                    c_card, c_btn = st.columns([4, 1.2])
                    with c_card:
                        st.markdown(
                            f"""
                            <div class="priority-card {prio_cls}">
                                <div style="display:flex;justify-content:space-between;align-items:center;">
                                    <strong style="font-size:1.1rem;">{call['bed_id']} — {lbl_disp}</strong>
                                    <span class="badge {badge_cls}">Prioritas {prio}</span>
                                </div>
                                <div class="sensor-meta">
                                    Waktu: <b>{jam}</b> &nbsp;|&nbsp;
                                    Confidence: <b>{call['confidence']:.0%}</b> &nbsp;|&nbsp;
                                    HC-SR04: <b>{dist_txt}</b> &nbsp;|&nbsp;
                                    LDR: <b>{ldr_txt}</b> &nbsp;|&nbsp;
                                    LED Hangat: <b>{led_txt}</b>
                                </div>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )
                    with c_btn:
                        st.write("")
                        if st.button(
                            "Menuju",
                            key=f"ack_{call['id']}",
                            type="primary" if prio == "Tinggi" else "secondary",
                            use_container_width=True,
                        ):
                            if st.session_state.sim_mode:
                                acknowledge_bed_calls(call["bed_id"], call_id=call["id"])
                                msg = f"Balasan 'Menuju' dikirim ke {call['bed_id']} (Simulasi)."
                            else:
                                _, msg = mqtt_manager.publish_ack(call["bed_id"], call_id=call["id"])
                            st.session_state.last_ack_feedback = msg
                            st.session_state.last_oled_preview = (
                                f"[{call['bed_id']} OLED 0.96\"]\nPerawat sedang menuju"
                            )
                            st.rerun()

        with col_beds:
            st.subheader("Status Node Kasur")
            if st.session_state.last_oled_preview:
                st.caption("Pratinjau Balasan OLED Kasur Terakhir:")
                st.markdown(
                    f"<div class='oled-preview'>{st.session_state.last_oled_preview.replace(chr(10), '<br>')}</div>",
                    unsafe_allow_html=True,
                )
                st.write("")

            if not bed_statuses:
                st.caption("Belum ada heartbeat status kasur.")
            else:
                for bed in bed_statuses:
                    is_on = bool(bed["online"])
                    b_cls = "badge-online" if is_on else "badge-offline"
                    b_txt = "ONLINE" if is_on else "TERPUTUS"
                    dist_txt = f"{bed['distance_cm']:.1f} cm" if bed["distance_cm"] is not None else "-"
                    ldr_txt = str(bed["ldr_raw"]) if bed["ldr_raw"] is not None else "-"
                    led_txt = "ON" if bed["led_assist"] else "OFF"
                    last_seen = str(bed["last_seen"])[11:19]

                    with st.container(border=True):
                        st.markdown(
                            f"**{bed['bed_id']}** &nbsp; <span class='badge {b_cls}'>{b_txt}</span>",
                            unsafe_allow_html=True,
                        )
                        if not is_on:
                            st.warning("OLED Kasur: `KONEKSI TERPUTUS — TEKAN BEL RS`")
                        st.caption(
                            f"Jarak: {dist_txt} | LDR: {ldr_txt} | LED Hangat: {led_txt} | Terakhir: {last_seen}"
                        )

    with tab_history:
        st.subheader("Grafik & Log Panggilan Shift")
        if df_all.empty:
            st.info("Belum ada data log untuk ditampilkan.")
        else:
            ch1, ch2 = st.columns(2)
            with ch1:
                st.caption("Jumlah Panggilan per Kelas Isyarat")
                counts_label = df_all["label"].value_counts()
                st.bar_chart(counts_label)
            with ch2:
                st.caption("Jumlah Panggilan per Kasur")
                counts_bed = df_all["bed_id"].value_counts()
                st.bar_chart(counts_bed)

            st.caption("Tabel Log Shift Aktual")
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
            st.dataframe(df_all[display_cols], use_container_width=True, hide_index=True)

            csv_bytes = df_all[display_cols].to_csv(index=False).encode("utf-8")
            st.download_button(
                label="Unduh Log Shift (CSV)",
                data=csv_bytes,
                file_name="signcare_shift_log.csv",
                mime="text/csv",
            )

    with tab_llm:
        st.subheader("Ringkasan Serah Terima Shift & Tanya-Jawab Log")
        st.caption(
            "Guardrail PRD: LLM hanya merangkum log faktual (angka dari data aktual) "
            "dan dilarang memberikan diagnosis medis atau saran klinis."
        )

        provider_choice = st.selectbox(
            "Mode Ringkasan",
            options=["none", "gemini", "ollama"],
            index=["none", "gemini", "ollama"].index(LLM_PROVIDER)
            if LLM_PROVIDER in ("none", "gemini", "ollama")
            else 0,
            format_func=lambda p: {
                "none": "Faktual Lokal (Tanpa LLM / Offline)",
                "gemini": f"Google Gemini ({GEMINI_MODEL})",
                "ollama": f"Ollama Lokal ({OLLAMA_MODEL})",
            }[p],
        )

        col_l1, col_l2 = st.columns([1, 2])
        with col_l1:
            gen_summary = st.button("Buat Ringkasan Shift", type="primary", use_container_width=True)
        with col_l2:
            question = st.text_input(
                "Tanya Log Shift (opsional)",
                placeholder="Contoh: Kasur mana yang paling sering minta bantuan toilet?",
                label_visibility="collapsed",
            )

        if gen_summary or question:
            summary_text, exec_mode = generate_shift_summary(
                df=df_all,
                question=question if question.strip() else None,
                provider=provider_choice,
                gemini_api_key=GEMINI_API_KEY,
                gemini_model=GEMINI_MODEL,
                ollama_base_url=OLLAMA_BASE_URL,
                ollama_model=OLLAMA_MODEL,
            )
            st.caption(f"Sumber: **{exec_mode}**")
            st.markdown(summary_text)


# Gunakan auto-refresh fragment di mode MQTT Live (tanpa flicker)
if not st.session_state.sim_mode and hasattr(st, "fragment"):
    @st.fragment(run_every="2s")
    def _live_fragment() -> None:
        _render_live_monitor()

    _live_fragment()
else:
    _render_live_monitor()
