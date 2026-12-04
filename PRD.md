# Product Requirements Document (PRD): SignCare

> **Dokumen Acuan Resmi Produk, Teknis, & Instruksi AI Coding Assistant**  
> **Proyek:** SignCare — Bel Perawat Berbasis Isyarat Statis untuk Pasien Tuli di Bangsal Rawat Inap Menggunakan Edge Computer Vision, IoT, dan Ringkasan Shift LLM  
> **Program:** Samsung Innovation Campus (SIC) Batch 8 — Selection Phase 3 (*AI: Crafting Thoughts for Machines*)  
> **Kategori Tema:** Smart Assistance (Edge AI Vision)

---

## Cara Menggunakan Dokumen Ini untuk Tim & AI Assistant

Sebelum meminta AI menulis kode (firmware ESP32, skrip dataset/ML, dashboard Streamlit, atau integrasi LLM), **sertakan atau referensikan `PRD.md` ini sebagai konteks utama**. Semua implementasi harus mematuhi batas ruang lingkup, arsitektur perangkat keras, protokol komunikasi, dan larangan keras (*Non-Goals / Guardrails*) di bawah ini agar kode antar-anggota tetap sinkron dan tidak melenceng dari kebutuhan produk maupun penilaian Stage 3.

---

## 1. Ringkasan Produk & Pernyataan Masalah

### Pernyataan Masalah
Pasien Tuli di bangsal rawat inap tidak dapat menyampaikan kebutuhan spesifik kepada perawat yang tidak menguasai **BISINDO (Bahasa Isyarat Indonesia)**:
1. **Bel pasien konvensional** hanya mengirim sinyal biner (*memanggil / tidak*) tanpa informasi kebutuhan.
2. **Interkom suara dua arah (*nurse call speaker-mic*)** sama sekali tidak dapat digunakan oleh pasien Tuli untuk berbicara maupun mendengar respons.
3. **Masker APD perawat** menghalangi pasien Tuli melakukan *lip-reading* (membaca gerak bibir), sementara beban kerja perawat di bangsal (terutama malam hari) tinggi.
4. **Bel multi-tombol bergambar atau ponsel pribadi** mengharuskan pasien menjangkau perangkat fisik atau mengoperasikan layar saat sedang lemah atau kesakitan.

### Solusi yang Diusulkan
**SignCare** adalah sistem IoT & Edge AI Vision **pelengkap bel pasien biasa** (*bukan pengganti*) untuk satu pasangan pengguna dan satu lokasi spesifik:
> **Pasien Tuli di kasur bangsal rawat inap $\leftrightarrow$ Perawat di *nurse station*.**

Pasien cukup mengangkat tangan di udara dalam posisi berbaring atau setengah duduk untuk membentuk salah satu dari **5 pose isyarat statis** dan menahannya selama 2 detik (*Hold-to-Confirm*, kecuali `Darurat` yang langsung terkirim). Perawat menerima panggilan beserta jenis kebutuhan dan prioritasnya di **Dashboard Streamlit (*Nurse Station*)**, lalu dapat mengirim balasan `"Menuju"` kembali ke layar OLED di samping kasur pasien.

---

## 2. Guardrails & Batasan Keras (Non-Goals untuk Tim & AI)

AI Assistant dan anggota tim **DILARANG** menambahkan atau mengubah hal-hal berikut tanpa revisi resmi PRD:

| Aturan | Ketentuan Keras |
| :--- | :--- |
| **Jumlah Kelas** | **Tepat 6 kelas** (`Netral`, `Darurat`, `Nyeri`, `Minum`, `Toilet`, `Panggil_Perawat`). **Dilarang** membuat klaim "penerjemah penuh BISINDO", "puluhan isyarat", atau menambah kelas `Ya` untuk konfirmasi. |
| **Sisi Kasur Pasien** | **0 tombol fisik & 0 buzzer** di sisi kasur. Konfirmasi menggunakan *Hold-to-Confirm* (menahan pose 2 detik) + *auto-cancel* (menurunkan tangan). Bel RS bawaan tetap menjadi cadangan keselamatan utama. |
| **Sisi *Nurse Station*** | **Tidak ada board ESP32 kedua dan tidak ada buzzer fisik** di *nurse station*. Sisi perawat sepenuhnya menggunakan **Dashboard Streamlit (+ alert suara browser/laptop & notifikasi Telegram opsional)**. |
| **Privasi Kamera** | **Dilarang** mengunggah, menyimpan di cloud, atau mengirim foto/video mentah ke broker MQTT. Inferensi CV berjalan 100% lokal di ESP32-CAM (Edge Impulse); hanya label + *confidence* yang dikirim. |
| **Sensor Gerak** | **Dilarang** menggunakan sensor PIR (karena pasien terbaring diam membuat PIR membaca `LOW`). Gunakan **HC-SR04** sebagai *Inference Gate* (dengan *fail-safe bypass* `Darurat`, dan siap dilepas jika uji A/B tidak efektif). |
| **Batasan LLM** | LLM **hanya** menyusun ringkasan serah terima *shift* dan tanya-jawab log faktual. **Dilarang** menghasilkan diagnosis medis, saran klinis, atau menebak penyebab keluhan. |
| **Lokasi & Kasus Pakai** | Hanya untuk **kasur bangsal rawat inap**. Di luar ruang lingkup: loket umum, sekolah, transportasi, *Silent SOS* / korban intimidasi, atau klaim "bel bersama higienis/*touchless*". |

---

## 3. Spesifikasi Fungsional & Kelas Isyarat

### 3.1 Daftar 6 Kelas Isyarat Statis
Isyarat dipilih bersama pengguna BISINDO dengan dua syarat wajib: **(1) dapat dikenali dari satu frame diam ($96 \times 96$ px)** dan **(2) bentuk tangan antar-kelas berbeda jelas**. Jika isyarat BISINDO asli berupa gerakan, pose puncaknya diambil sebagai pose statis dan dicatat sebagai keterbatasan sistem.

| Kelas | Prioritas | Aturan Deteksi & Eksekusi |
| :--- | :---: | :--- |
| **`Netral`** | — | Posisi diam maupun **aktivitas harian di kasur** (garuk kepala, betulin selimut, pegang HP). Tidak memicu panggilan. |
| **`Darurat`** | **Tinggi** | **Tanpa *Hold-to-Confirm* (langsung terkirim)**. Wajib stabil **$\ge 6$ frame berturut-turut** dan ***confidence* $> 0.90$**. Memiliki ***fail-safe bypass*** terhadap gate HC-SR04 jika ***confidence* $> 0.92$**. |
| **`Nyeri`** | **Sedang** | Stabil **$\ge 3$ frame berturut-turut** $\rightarrow$ tampil di OLED $\rightarrow$ *Hold-to-Confirm* **2 detik** $\rightarrow$ kirim ke MQTT. |
| **`Minum`** | **Biasa** | Stabil **$\ge 3$ frame berturut-turut** $\rightarrow$ tampil di OLED $\rightarrow$ *Hold-to-Confirm* **2 detik** $\rightarrow$ kirim ke MQTT. |
| **`Toilet`** | **Biasa** | Stabil **$\ge 3$ frame berturut-turut** $\rightarrow$ tampil di OLED $\rightarrow$ *Hold-to-Confirm* **2 detik** $\rightarrow$ kirim ke MQTT. |
| **`Panggil_Perawat`** | **Biasa** | Stabil **$\ge 3$ frame berturut-turut** $\rightarrow$ tampil di OLED $\rightarrow$ *Hold-to-Confirm* **2 detik** $\rightarrow$ kirim ke MQTT. |

### 3.2 State Machine Interaksi Sisi Kasur (ESP32 DevKit)
1. **Monitor Koneksi (*Fail-Safe*):** ESP32 DevKit terus memantau koneksi Wi-Fi & broker MQTT Online. Jika terputus, OLED wajib langsung menampilkan:  
   `"KONEKSI TERPUTUS — TEKAN BEL RS"`
2. **Pencahayaan Adaptif (LDR + LED Redup Hangat):** Jika pembacaan LDR melewati ambang gelap, nyalakan LED redup bernuansa hangat yang diarahkan **khusus ke area tangan** agar tidak mengganggu tidur pasien.
3. **Gerbang Jarak (HC-SR04 *Inference Gate*):**
   - Zona aktif tangan terangkat: **20–70 cm**.
   - Jika jarak di luar 20–70 cm, prediksi kelas non-darurat diabaikan.
   - **Aturan *Fail-Safe* `Darurat`:** Jika prediksi adalah `Darurat` dengan *confidence* $> 0.92$, **gate HC-SR04 di-bypass** agar kondisi kritis tetap diproses.
   - *Catatan Implementasi:* Sediakan konstanta/flag konfigurasi (mis. `#define ENABLE_HCSR04_GATE true`) agar pengujian A/B (dengan vs tanpa HC-SR04) dapat dilakukan tanpa merusak kode utama.
4. **Deteksi Stabilitas & *Hold-to-Confirm*:**
   - **Jalur `Darurat`:** Jika berturut-turut $\ge 6$ frame berlabel `Darurat` dengan `conf > 0.90` $\rightarrow$ langsung publish ke MQTT + nyalakan LED indikator.
   - **Jalur Non-Darurat:** Jika berturut-turut $\ge 3$ frame kelas sama $\rightarrow$ masuk fase *Hold-to-Confirm* selama **2000 ms**.
     - OLED menampilkan nama kelas + *progress bar* / hitung mundur (contoh: `"MINUM — Tahan pose 2 dtk"`).
     - Jika pose tetap stabil selama 2 detik penuh $\rightarrow$ publish event ke MQTT + tampilkan konfirmasi singkat di OLED.
     - Jika tangan diturunkan atau label kembali ke `Netral` sebelum 2 detik $\rightarrow$ ***auto-cancel*** dan kembali ke state Idle.
5. **Balasan Dua Arah dari Perawat:** Saat menerima pesan balasan MQTT `"Menuju"` dari Dashboard Streamlit, OLED kasur menampilkan:  
   `"Perawat sedang menuju"`

---

## 4. Arsitektur Sistem & Spesifikasi Hardware

### 4.1 Diagram Alur Sistem

```mermaid
flowchart LR
    subgraph Bedside["Sisi Kasur Pasien (0 Tombol & 0 Buzzer)"]
        CAM["ESP32-CAM OV2640 (50-80 cm)"] --> EI["Edge Impulse CNN (6 Kelas Statis)"]
        HCSR["HC-SR04 + Pembagi Tegangan (Gate 20-70 cm, Bypass Darurat >0.92)"] --> DEV["ESP32 DevKit (Node Kasur)"]
        LDR["Sensor LDR"] --> DEV
        EI -- "UART: #LABEL,CONF\n" --> DEV
        DEV --> OLED["OLED 0.96 I2C (Hold-to-Confirm, Balasan, Alert Putus)"]
        DEV --> LEDI["LED Indikator Status"]
        DEV --> LGT["LED Redup Hangat (Area Tangan)"]
    end

    subgraph NurseStation["Sisi Perawat (Dashboard via MQTT Online)"]
        DEV -- "MQTT Online (Kasur, Kebutuhan, Prioritas, Sensor)" --> ST["Dashboard Streamlit (Alert Suara/Visual + Log)"]
        ST -- "MQTT Balasan ('Menuju')" --> DEV
        ST -. "Opsional" .-> TG["Telegram Bot Perawat"]
        ST -. "Opsional" .-> LLM["LLM (Gemini / Ollama): Ringkasan Shift"]
    end
```

### 4.2 Daftar Komponen & Pemetaan Pin (Wajib Konsisten)

| Komponen | Pin Sumber | Pin Tujuan (ESP32 DevKit) | Catatan Teknis Wajib |
| :--- | :--- | :--- | :--- |
| **ESP32-CAM (OV2640)** *(port USB)* | `U0T` (TX) / `GND` | `GPIO 16` (RX2) / `GND` | Suplai **5V stabil tersendiri** ($\ge 1\text{ A}$), **JANGAN** ambil daya dari pin `3V3` ESP32 DevKit. Cabut jumper `U0T` saat upload firmware. |
| **HC-SR04** | `TRIG` / `ECHO` | `GPIO 18` / `GPIO 19` | **Pin `ECHO` (5V) WAJIB melewati pembagi tegangan ($1\,\text{k}\Omega$ & $2\,\text{k}\Omega$)** agar turun ke 3,3V sebelum masuk `GPIO 19`. |
| **Sensor LDR (4-pin)** | `VCC` / `GND` / `AO` | `3,3V` / `GND` / `GPIO 34` (ADC1) | `VCC` wajib ke `3,3V` agar output analog `AO` aman untuk ADC ESP32. |
| **OLED 0,96" I2C** | `SDA` / `SCL` / `VCC` | `GPIO 21` / `GPIO 22` / `3,3V` | Alamat I2C standar `0x3C`. |
| **LED Indikator & LED Redup Hangat** | Anoda (via $220\,\Omega$) | `GPIO 26`, `GPIO 27` / `GPIO 32` | LED redup hangat dipasang terarah ke area tangan saja. |

---

## 5. Kontrak Data & Protokol Komunikasi

Semua modul perangkat lunak dan firmware wajib mengikuti format kontrak data berikut agar integrasi antar-anggota tim berjalan mulus.

### 5.1 Protokol UART (ESP32-CAM $\rightarrow$ ESP32 DevKit)
Karena pin `U0T` ESP32-CAM mengeluarkan log sistem saat *boot*, setiap baris prediksi **wajib diawali karakter `#`**:
- **Format:** `#<LABEL>,<CONFIDENCE>\n`
- **Contoh valid:**
  - `#MINUM,0.91\n`
  - `#DARURAT,0.95\n`
  - `#Netral,0.88\n`
- **Aturan Parser di ESP32 DevKit:** Abaikan seluruh baris yang tidak diawali `#`; validasi label termasuk dalam 6 kelas resmi; *parse* confidence sebagai `float` (0.00–1.00).

### 5.2 Protokol MQTT Online (ESP32 DevKit $\leftrightarrow$ Dashboard Streamlit)
Gunakan satu namespace topik yang konsisten (misal prefix `signcare/bed/<bed_id>/...`):

1. **Event Panggilan Pasien (Kasur $\rightarrow$ Nurse Station)**
   - **Topik:** `signcare/bed/{bed_id}/call`
   - **Payload JSON:**
     ```json
     {
       "bed_id": "Kasur-3",
       "label": "Minum",
       "priority": "Biasa",
       "confidence": 0.91,
       "distance_cm": 42.5,
       "ldr_raw": 1450,
       "led_assist": true,
       "timestamp_ms": 1733326711000
     }
     ```
   - Nilai `priority` wajib terpetakan: `"Tinggi"` (`Darurat`), `"Sedang"` (`Nyeri`), `"Biasa"` (`Minum`, `Toilet`, `Panggil_Perawat`).

2. **Telemetri / Heartbeat Status Kasur (Kasur $\rightarrow$ Nurse Station)**
   - **Topik:** `signcare/bed/{bed_id}/status`
   - **Payload JSON:**
     ```json
     {
       "bed_id": "Kasur-3",
       "online": true,
       "distance_cm": 58.0,
       "ldr_raw": 2100,
       "led_assist": false
     }
     ```
   - *Catatan:* Gunakan MQTT *Last Will and Testament (LWT)* dengan `online: false` agar dashboard mendeteksi jika node kasur terputus mendadak.

3. **Balasan Perawat (Nurse Station $\rightarrow$ Kasur)**
   - **Topik:** `signcare/bed/{bed_id}/ack`
   - **Payload JSON:**
     ```json
     {
       "bed_id": "Kasur-3",
       "action": "Menuju",
       "message": "Perawat sedang menuju",
       "nurse_timestamp": "2026-12-04T22:40:00+07:00"
     }
     ```

### 5.3 Format Metadata Dataset (`dataset_metadata.csv`)
Untuk memenuhi syarat administratif minimal 150 baris CSV berlabel sekaligus dataset citra Edge Impulse, setiap pengambilan foto harus menghasilkan 1 baris di `dataset_metadata.csv` ($\ge 150$ baris):
```csv
image_id,timestamp,person_id,posture_bed,distance_cm,ldr_raw,led_assist,label
img_0001.jpg,2026-12-04T20:15:01,P1,berbaring,45.2,2400,0,Minum
```

---

## 6. Spesifikasi Machine Learning, Dataset & Evaluasi

### 6.1 Protokol Pengambilan Dataset Asli
- **Lokasi:** Di atas **kasur atau matras** (bukan duduk di meja), kamera terpasang di tiang infus/rel kasur jarak **50–80 cm** dengan latar bantal dan selimut.
- **Variasi Subjek & Posisi:** Minimal **4 orang berbeda**, dalam 2 posisi pasien (**berbaring** telentang/miring ringan dan **setengah duduk**).
- **Variasi Pencahayaan:** Kondisi terang dan gelap/redup (dengan LED redup hangat menyala).
- **Kelas `Netral`:** Wajib menyertakan aktivitas normal di kasur (garuk kepala, betulin selimut, memegang HP).
- **Mode Terpisah:** Mode rekam dataset terpisah dari mode pakai dan dilakukan dengan persetujuan subjek.
- **Uji Kecil Awal:** Latih model CNN ($96 \times 96$ px) di Edge Impulse menggunakan *4-fold leave-one-person-out*. Jika akurasi di bawah ~80%, kurangi jumlah kelas atau ganti bentuk pose statis bersama pengguna BISINDO.

### 6.2 7 Metrik Evaluasi Wajib (Untuk Laporan Stage 3)
Setiap kode pengujian dan skrip analisis data harus mampu menghasilkan metrik berikut:
1. **Klasifikasi 4-Fold LOPO (6 Kelas):** *4-fold leave-one-person-out* (4 fold penuh, bukan single split 3:1) untuk **Accuracy, Precision, Recall, F1-score, dan Confusion Matrix**.
2. **Alarm Palsu Umum per Jam:** Pengujian rekaman **30–60 menit aktivitas biasa di kasur** (`Netral`) untuk kelas non-darurat (termasuk efek penyaringan *Hold-to-Confirm* 2 detik).
3. **Alarm Palsu `Darurat` per Jam:** Dihitung **terpisah** dengan aturan ketat ($\ge 6$ frame stabil & *confidence* $> 0.90$).
4. **Recall Kelas `Darurat`:** Dilaporkan terpisah untuk mengukur sensitivitas terhadap kejadian darurat nyata.
5. **Efektivitas Gate HC-SR04 (Uji A/B):** Perbandingan alarm palsu/jam **dengan HC-SR04 (20–70 cm + bypass `Darurat`)** vs **tanpa HC-SR04**. Jika tidak menurunkan alarm palsu akibat pantulan kasur/selimut, HC-SR04 dilepas pada rancangan final.
6. **Akurasi Terang vs Gelap & Latensi:** Perbandingan akurasi kondisi terang, gelap tanpa LED, gelap dengan LED redup hangat, serta pengukuran latensi dari isyarat hingga tampil di *nurse station*.
7. **Validasi Pengguna Nyata:** Wawancara **1–2 perawat** (kendala interkom suara & alur *nurse station*) dan **1–2 orang Tuli pengguna BISINDO** (uji keterpahaman 6 kelas + *Hold-to-Confirm*, serta perbandingan jujur **SignCare vs bel 5 tombol bergambar**).

---

## 7. Spesifikasi Dashboard Nurse Station & Integrasi LLM

### 7.1 Dashboard Streamlit (*Nurse Station*)
Dashboard berjalan di laptop/monitor perawat (Python + Streamlit) dan **wajib memiliki fitur**:
- **Koneksi MQTT Online** untuk menerima panggilan dan status kasur secara *real-time*.
- **Kartu Kasur *Real-Time*:** Menampilkan nomor kasur, kelas kebutuhan, badge **prioritas (`Tinggi` / `Sedang` / `Biasa`)**, *confidence score*, jarak HC-SR04, dan intensitas LDR.
- **Alert Suara & Visual Otomatis:** Membunyikan notifikasi audio di dashboard (berbeda atau lebih tegas untuk prioritas `Tinggi`/`Darurat`) tanpa membangunkan bangsal.
- **Tombol `"Menuju"`:** Mengirim balasan MQTT ke node kasur agar OLED pasien menampilkan `"Perawat sedang menuju"`.
- **Notifikasi Telegram (Opsional):** Mengirim pesan prioritas ke bot Telegram perawat yang sedang berkeliling bangsal.
- **Riwayat & Visualisasi:** Grafik tren panggilan dan tabel log *shift* (disimpan lokal, mis. CSV/SQLite).
- **Mode Simulasi (*Offline/Standalone Mode*):** Toggle untuk menguji seluruh alur UI dashboard, alert suara, penyimpanan log, dan ringkasan LLM **tanpa harus terhubung ke hardware ESP32 atau broker MQTT**.

### 7.2 Integrasi LLM (Satu Peran Aman)
- **Provider:** Google Gemini API (free tier) atau Ollama lokal.
- **Keamanan:** API key disimpan di `.env` (pastikan `.env` masuk `.gitignore`, jangan pernah di-*commit*).
- **Peran Tunggal:** Menyusun **ringkasan serah terima *shift*** perawat dan tanya-jawab faktual atas log panggilan.
  - *Contoh output yang benar:* `"Kasur 3: minta minum 4x, nyeri 2x (pukul 01.10 dan 03.40), tidak ada darurat."`
- **Batasan & *Graceful Degradation*:**
  - Semua angka diambil dari data log aktual (bukan halusinasi LLM).
  - Prompt sistem wajib melarang LLM menebak diagnosis atau penyebab klinis.
  - Jika API/service LLM tidak tersedia, deteksi Edge AI, *Hold-to-Confirm*, MQTT, Dashboard Streamlit, dan Mode Simulasi **wajib tetap berjalan penuh tanpa error fatal**.

---

## 8. Konteks Repository & Struktur Kerja Tim

Repository saat ini menggunakan **PlatformIO (`esp32dev`, framework `arduino`, `monitor_speed = 115200`)** di direktori root. Untuk menjaga kerapian saat pengerjaan paralel:

```text
signcare-iot/
├── platformio.ini          # Konfigurasi PlatformIO untuk ESP32 DevKit (node kasur)
├── src/                    # Firmware ESP32 DevKit (UART parser, HC-SR04, LDR, OLED, Hold-to-Confirm, MQTT)
├── firmware_cam/           # Firmware ESP32-CAM (Edge Impulse inference + output UART #LABEL,CONF)
├── dashboard/              # Aplikasi Streamlit Nurse Station, Telegram alert, Simulator, & modul LLM
├── data/                   # dataset_metadata.csv & skrip evaluasi (4-fold LOPO, uji A/B, alarm palsu)
├── .env.example            # Template kredensial MQTT, Gemini API, Telegram (jangan commit .env asli)
└── PRD.md                  # Dokumen acuan utama ini
```

### Pembagian Peran Tim
| Peran | Fokus Pengerjaan |
| :--- | :--- |
| **Hardware (Sisi Kasur)** | Rangkaian ESP32-CAM + ESP32 DevKit di Breadboard MB102, pembagi tegangan HC-SR04 ($1\,\text{k}\Omega$/$2\,\text{k}\Omega$), LDR ke `3.3V`, LED redup hangat, LED indikator, OLED I2C (0 tombol & 0 buzzer di kasur). |
| **Firmware & IoT** | Protokol UART `#LABEL,CONF`, gate HC-SR04 (20–70 cm + bypass `Darurat`), *Hold-to-Confirm* 2 dtk, aturan $\ge 6$ frame `Darurat`, MQTT Online dua arah, LWT & alert `"KONEKSI TERPUTUS — TEKAN BEL RS"`. |
| **Data, ML & Evaluasi** | Pengambilan dataset di kasur (4 orang, berbaring & setengah duduk), `dataset_metadata.csv` ($\ge 150$ baris), training Edge Impulse, 4-fold LOPO, uji alarm palsu 30–60 menit, uji A/B HC-SR04, uji terang/gelap. |
| **Dashboard, LLM & Dokumentasi** | Dashboard Streamlit + alert suara + tombol `"Menuju"` + Mode Simulasi, Telegram opsional, ringkasan *shift* LLM, validasi ke perawat & pengguna Tuli, laporan `.docx` & video `.mp4`. |

---

## 9. Definition of Done (Checklist Verifikasi Produk)

Suatu fitur atau integrasi dinyatakan selesai apabila memenuhi seluruh kriteria berikut:
- [ ] **Hardware & Firmware:** ESP32-CAM mengirim `#LABEL,CONF\n` ke `GPIO 16` ESP32 DevKit tanpa *boot-garbage*; pembagi tegangan HC-SR04 terpasang aman; OLED menampilkan *Hold-to-Confirm* 2 detik dan pesan `"KONEKSI TERPUTUS — TEKAN BEL RS"` saat Wi-Fi/MQTT diputus.
- [ ] **Keamanan Kelas `Darurat`:** `Darurat` terpicu hanya pada $\ge 6$ frame berturut-turut dengan `conf > 0.90`, langsung terkirim tanpa *Hold-to-Confirm*, dan tetap lolos jika `conf > 0.92` meski jarak di luar 20–70 cm.
- [ ] **Komunikasi Dua Arah:** Panggilan dari kasur muncul *real-time* di Dashboard Streamlit dengan prioritas & suara alert; klik `"Menuju"` memunculkan `"Perawat sedang menuju"` di OLED kasur.
- [ ] **Privasi & Ketahanan LLM:** Tidak ada gambar dikirim lewat MQTT; Mode Simulasi dan seluruh sistem tetap berfungsi normal meskipun LLM offline atau API key tidak diset.
- [ ] **Validasi & Evaluasi:** Seluruh **7 metrik evaluasi** terukur lengkap dan wawancara pengguna Tuli (termasuk perbandingan SignCare vs bel 5 tombol bergambar) serta perawat terdokumentasi.
