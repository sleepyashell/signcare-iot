# Pembagian Tugas Tim — SignCare (SIC Batch 8 Stage 3)

> **Acuan Utama:** [`PRD.md`](./PRD.md)  
> **Anggota Tim:** Yuma, Adit, Umar, Rey  
> **Catatan:** Peran **Umar** dan **Rey** dapat ditukar sesuai ketersediaan komponen hardware fisik dan kenyamanan di ML/Python.

---

## 1. Ringkasan Pembagian Peran

| Anggota | Peran Utama | Area / Direktori Kerja | Status Awal |
| :--- | :--- | :--- | :--- |
| **Yuma** | Dashboard *Nurse Station*, LLM & Integrasi End-to-End | `dashboard/`, `.env.example`, Laporan | Dashboard Streamlit + simulator + MQTT + LLM sudah dibuat |
| **Adit** | Firmware Node Kasur (ESP32 DevKit) & Simulasi Wokwi | `platformio.ini`, `src/` | Sedang eksplorasi `platformio.ini` & Wokwi |
| **Umar** | Dataset, Edge AI (Edge Impulse) & Skrip Evaluasi | `firmware_cam/`, `data/` | Belum mulai |
| **Rey** | Hardware Fisik (Sisi Kasur), Rigging Uji & Validasi Pengguna | Rangkaian fisik MB102, wawancara & dokumentasi | Belum mulai |

---

## 2. Detail Tugas per Anggota

### A. Yuma — Dashboard *Nurse Station*, LLM & Integrasi End-to-End
**Direktori:** `dashboard/`

- [x] Bangun fondasi Dashboard Streamlit (`app.py`, `mqtt_client.py`, `simulator.py`, `storage.py`, `telegram_alert.py`, `llm_service.py`).
- [ ] **Integrasi MQTT real-time** dengan firmware ESP32 DevKit (Adit):
  - Pastikan topik & payload `signcare/bed/{bed_id}/call`, `status` (termasuk LWT `online: false`), dan `ack` sesuai kontrak di `PRD.md` Bagian 5.2.
  - Uji tombol **`"Menuju"`** hingga muncul `"Perawat sedang menuju"` di OLED/Wokwi.
- [ ] **Verifikasi fitur & guardrails dashboard:**
  - Alert suara otomatis (dibedakan/lebih tegas untuk prioritas `Tinggi`/`Tolong`).
  - *Graceful degradation*: sistem & Mode Simulasi tetap berjalan penuh meski API key LLM kosong atau offline.
  - Pastikan `.env` tidak pernah ter-commit (hanya `.env.example`).
- [ ] **Finalisasi & Laporan:** satukan hasil log *shift*, grafik dashboard, dan bantu penyusunan laporan `.docx` serta video demo `.mp4`.

---

### B. Adit — Firmware Node Kasur (ESP32 DevKit) & Simulasi Wokwi
**Direktori:** `platformio.ini`, `src/`

- [ ] **Konfigurasi PlatformIO & Wokwi:**
  - Tambahkan/sesuaikan environment `[env:esp32dev]` di `platformio.ini` untuk node kasur (saat ini masih `[env:esp32cam]`).
  - Buat simulasi Wokwi dengan komponen: ESP32 DevKit, HC-SR04, LDR, OLED 0.96" I2C (`0x3C`), LED indikator, dan LED redup hangat (**0 tombol & 0 buzzer**).
- [ ] **Parser UART (`GPIO 16` / RX2):**
  - Baca format `#<LABEL>,<CONFIDENCE>\n` dari ESP32-CAM dan abaikan *boot-garbage* (baris tanpa awalan `#`).
  - Validasi hanya 4 kelas resmi (`0: Netral`, `1: Tolong`, `2: Toilet`, `3: Sakit`).
- [ ] **State Machine Sisi Kasur (`PRD.md` Bagian 3.2):**
  - **HC-SR04 *Inference Gate* (20–70 cm):** sediakan flag `#define ENABLE_HCSR04_GATE true` untuk uji A/B, plus *fail-safe bypass* `Tolong` jika `conf > 0.92`.
  - **Jalur `Tolong`:** wajib stabil $\ge 6$ frame berturut-turut & `conf > 0.90` $\rightarrow$ langsung publish MQTT tanpa *Hold-to-Confirm*.
  - **Jalur Non-Darurat (`Toilet`, `Sakit`):** stabil $\ge 3$ frame $\rightarrow$ tampil di OLED + *Hold-to-Confirm* **2 detik** (progress bar / hitung mundur) $\rightarrow$ publish MQTT, atau *auto-cancel* jika kembali ke `Netral`.
  - **Pencahayaan Adaptif:** pembacaan LDR (`GPIO 34`) melewati ambang gelap $\rightarrow$ nyalakan LED redup hangat (`GPIO 32`).
- [ ] **MQTT Online Dua Arah & Fail-Safe:**
  - Publish `call` & `status` (dengan MQTT **LWT** `online: false`).
  - Subscribe `ack` $\rightarrow$ tampilkan `"Perawat sedang menuju"` di OLED.
  - Jika Wi-Fi atau MQTT terputus $\rightarrow$ OLED langsung tampilkan `"KONEKSI TERPUTUS — TEKAN BEL RS"`.

---

### C. Umar — Dataset, Edge AI (Edge Impulse) & Skrip Evaluasi
**Direktori:** `firmware_cam/`, `data/`

- [ ] **Protokol & Pengambilan Dataset Asli (`PRD.md` Bagian 6.1):**
  - Koordinasikan 4 pose statis (`0: Netral`, `1: Tolong`, `2: Toilet`, `3: Sakit`) yang jelas perbedaannya dari 1 frame diam ($96 \times 96$ px).
  - Ambil dataset di atas kasur/matras (jarak kamera 50–80 cm, latar bantal/selimut) dengan **4 subjek** (seluruh anggota tim), 2 posisi (**berbaring** & **setengah duduk**), kondisi **terang & gelap** (dengan LED redup hangat), serta aktivitas normal kasur untuk kelas `Netral` (garuk kepala, betulin selimut, pegang HP).
- [ ] **Metadata Dataset:**
  - Buat `data/dataset_metadata.csv` ($\ge 150$ baris) dengan kolom: `image_id,timestamp,person_id,posture_bed,distance_cm,ldr_raw,led_assist,label`.
- [ ] **Training Edge Impulse & Firmware ESP32-CAM (`firmware_cam/`):**
  - Latih model CNN $96 \times 96$ px (4 kelas) di Edge Impulse / pipeline `data/model_arch.py`.
  - Export library Arduino & buat firmware ESP32-CAM di `firmware_cam/` yang mengeluarkan `#<LABEL>,<CONFIDENCE>\n` lewat pin `U0T` (100% inferensi lokal, **tanpa** mengirim gambar ke MQTT/cloud).
- [ ] **Skrip Evaluasi & Pengukuran Metrik #1–#6 (`PRD.md` Bagian 6.2):**
  1. *4-fold Leave-One-Person-Out (LOPO)*: Accuracy, Precision, Recall, F1-score, Confusion Matrix.
  2. Alarm palsu umum per jam (uji 30–60 menit aktivitas biasa di kasur).
  3. Alarm palsu `Tolong` per jam (terpisah, $\ge 6$ frame & `conf > 0.90`).
  4. Recall kelas `Tolong` secara terpisah.
  5. Uji A/B HC-SR04 (dengan vs tanpa gate 20–70 cm).
  6. Perbandingan akurasi terang vs gelap tanpa LED vs gelap dengan LED redup hangat + pengukuran latensi.

---

### D. Rey — Hardware Fisik (Sisi Kasur), Rigging Uji & Validasi Pengguna
**Area:** Perakitan fisik Breadboard MB102, pengujian lapangan, validasi & dokumentasi

- [ ] **Perakitan Hardware Sisi Kasur (`PRD.md` Bagian 4.2):**
  - **ESP32-CAM:** suplai **5V stabil terpisah ($\ge 1$ A)** — jangan ambil daya dari `3V3` ESP32 DevKit; hubungkan `U0T` $\rightarrow$ `GPIO 16` (RX2) & `GND` bersama (cabut jumper `U0T` saat upload firmware).
  - **HC-SR04:** `TRIG` $\rightarrow$ `GPIO 18`, `ECHO` $\rightarrow$ `GPIO 19` **wajib melewati pembagi tegangan ($1\,\text{k}\Omega$ & $2\,\text{k}\Omega$)**.
  - **LDR (4-pin):** `VCC` ke `3.3V`, `GND` ke `GND`, `AO` ke `GPIO 34`.
  - **OLED 0.96" I2C:** `SDA` $\rightarrow$ `GPIO 21`, `SCL` $\rightarrow$ `GPIO 22`, `VCC` $\rightarrow$ `3.3V`.
  - **LED:** LED indikator (`GPIO 26`/`GPIO 27`) & LED redup hangat (`GPIO 32`, diarahkan ke area tangan saja) via resistor $220\,\Omega$.
  - Pastikan **0 tombol fisik & 0 buzzer** di sisi kasur.
- [ ] **Rigging Pengujian Kasur:**
  - Siapkan dudukan kamera jarak 50–80 cm (simulasi tiang infus/rel kasur) untuk pengambilan dataset dan uji alarm palsu 30–60 menit bersama Umar.
- [ ] **Validasi Pengguna Nyata (Metrik #7) & Dokumentasi:**
  - Wawancara **1–2 perawat** (kendala interkom suara & alur *nurse station*).
  - Wawancara **1–2 orang Tuli pengguna BISINDO** (uji keterpahaman 4 kelas + *Hold-to-Confirm*, serta perbandingan jujur **SignCare vs bel 3 tombol bergambar**).
  - Dokumentasikan foto rangkaian, sesi uji coba, dan rekam bahan video demo `.mp4` untuk laporan `.docx`.

---

## 3. Alur Kerja Paralel (Agar Tidak Saling Tunggu)

1. **Fase 1 — Jalan Paralel:**
   - **Yuma & Adit:** uji integrasi **Wokwi $\leftrightarrow$ MQTT Online $\leftrightarrow$ Dashboard Streamlit** tanpa menunggu hardware fisik/Edge Impulse (input `#TOILET,0.91` disimulasikan lewat Serial Monitor di Wokwi).
   - **Umar & Rey:** siapkan rigging kasur, rakit rangkaian fisik di MB102, ambil dataset 4 orang (kalian berempat), dan jadwalkan wawancara perawat + pengguna BISINDO.
2. **Fase 2 — Integrasi Hardware & Edge AI:**
   - Flash `firmware_cam/` (Umar) ke ESP32-CAM dan `src/` (Adit) ke ESP32 DevKit pada rangkaian fisik (Rey), lalu hubungkan kabel UART `U0T` $\rightarrow$ `GPIO 16`.
   - Uji end-to-end hingga muncul di Dashboard Streamlit (Yuma) dan balasan `"Menuju"` tampil di OLED.
3. **Fase 3 — Pengujian 7 Metrik & Finalisasi:**
   - Jalankan uji 30–60 menit alarm palsu, uji A/B HC-SR04, dan uji terang/gelap (Umar & Rey bersama Adit/Yuma).
   - Gabungkan semua hasil evaluasi, validasi wawancara, laporan `.docx`, dan video `.mp4`.

---

## 4. Checklist Integrasi Akhir (Definition of Done)

- [ ] ESP32-CAM mengirim `#LABEL,CONF\n` ke `GPIO 16` ESP32 DevKit tanpa *boot-garbage*; tidak ada foto/video dikirim lewat MQTT.
- [ ] Pembagi tegangan HC-SR04 terpasang aman; OLED menampilkan *Hold-to-Confirm* 2 detik dan `"KONEKSI TERPUTUS — TEKAN BEL RS"` saat Wi-Fi/MQTT diputus.
- [ ] `Tolong` hanya terpicu pada $\ge 6$ frame berturut-turut (`conf > 0.90`), langsung terkirim tanpa *Hold-to-Confirm*, dan bypass HC-SR04 jika `conf > 0.92`.
- [ ] Panggilan muncul *real-time* di Dashboard Streamlit dengan prioritas & alert suara; klik `"Menuju"` menampilkan `"Perawat sedang menuju"` di OLED kasur.
- [ ] Seluruh **7 metrik evaluasi** terukur lengkap dan wawancara perawat + pengguna Tuli terdokumentasi.
