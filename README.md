# signcare-iot

Bel perawat berbasis isyarat tangan statis untuk pasien Tuli di bangsal rawat inap.
ESP32-CAM mengenali isyarat (Edge Impulse), ESP32 node kasur mengirim kebutuhan pasien
lewat MQTT ke node nurse station dan dashboard Streamlit.

Proyek Samsung Innovation Campus Batch 8, Stage 3.

## Cara pakai

1. Buka folder ini di VS Code (extension PlatformIO harus terpasang).
2. `git pull` sebelum mulai kerja.
3. Build (ikon ✓) dan Upload (ikon →) dari status bar PlatformIO, lalu buka Serial Monitor.
4. `git add .`, `git commit -m "..."`, `git push` setelah selesai.
