# SignCare — Dashboard Nurse Station (Streamlit)

Aplikasi dashboard sisi perawat (*Nurse Station*) sesuai `PRD.md` Section 5.2 & 7.

## Fitur Utama
- **Mode Simulasi (*Offline/Standalone Mode*):** Uji seluruh alur UI, alert suara browser, balasan `"Menuju"`, status kasur putus, log CSV/SQLite, dan ringkasan *shift* tanpa hardware ESP32 atau broker MQTT.
- **Mode MQTT Live:** Menerima panggilan (`signcare/bed/{bed_id}/call`), status/LWT (`signcare/bed/{bed_id}/status`), dan mengirim balasan `"Menuju"` (`signcare/bed/{bed_id}/ack`).
- **Alert Suara & Visual:** Pola bunyi berbeda untuk prioritas `Tinggi` (`Tolong`), `Sedang` (`Sakit`), dan `Biasa` (`Toilet`) lewat Web Audio API.
- **Ringkasan Shift LLM (*Graceful Degradation*):** Mendukung Google Gemini API, Ollama lokal, serta fallback faktual lokal 100% offline tanpa diagnosis medis.
- **Notifikasi Telegram (Opsional):** Aktifkan lewat `.env`.

## Instalasi & Menjalankan

1. Install dependensi Python:
   ```powershell
   pip install -r dashboard/requirements.txt
   ```
2. (Opsional untuk MQTT Live / Gemini / Telegram) Salin `.env.example` di root repo menjadi `.env` dan isi kredensialnya.
3. Jalankan dashboard dari root repo:
   ```powershell
   streamlit run dashboard/app.py
   ```
