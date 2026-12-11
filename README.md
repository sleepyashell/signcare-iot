# SignCare

Bel perawat berbasis isyarat tangan statis untuk pasien Tuli di ruang rawat inap.
Pasien membentuk isyarat di kasur, ESP32-CAM mengenalinya di perangkat (Edge Impulse FOMO),
ESP32 DevKit memutuskan kapan panggilan dikirim, lalu perawat menerima jenis kebutuhan dan
prioritasnya di dashboard. Balasan "Menuju" dari perawat tampil di OLED samping kasur.

Proyek Samsung Innovation Campus Batch 8, Stage 3. Acuan produk dan batasan: [PRD.md](PRD.md).

```
ESP32-CAM ──UART "#Toilet,0.91"──▶ ESP32 DevKit ──MQTT──▶ broker ──▶ Dashboard perawat
 (FOMO int8, di perangkat)          │ HC-SR04, LDR          ▲                │
                                    │ OLED, LED             └── "Menuju" ◀───┘
```

Gambar pasien tidak pernah dikirim ke MQTT atau cloud. Yang keluar dari ESP32-CAM hanya label
dan confidence.

## Isi repo

| Folder | Isi |
| --- | --- |
| `src/main.cpp` | Firmware node kasur (ESP32 DevKit): parser UART, aturan Tolong/Hold-to-Confirm, gate HC-SR04, LDR + LED hangat, OLED, MQTT dua arah |
| `src/diag_*.cpp` | Firmware diagnostik ESP32-CAM dan DevKit |
| `firmware_cam/` | Proyek PlatformIO terpisah untuk ESP32-CAM: inferensi, perekam dataset, uji UART, cek perangkat DevKit |
| `firmware_cam/lib/signcare-fomo-v3-final_inferencing/` | Library model hasil export Edge Impulse (Arduino, int8, EON) |
| `firmware_cam/tools/hw_monitor.py` | UI pemantau perangkat lewat USB DevKit (`localhost:8765`) |
| `dashboard/` | Dashboard nurse station (Flask `web_app.py` dan Streamlit `app.py`), MQTT, Telegram, ringkasan LLM, broker lokal |
| `data/` | Metadata dataset, anotasi FOMO, skrip rekam, augmentasi, export Edge Impulse, evaluasi LOPO. Detail: [data/README.md](data/README.md) |

Foto dataset (`data/images/`, `data/pilot/`) dan hasil export (`data/edge_impulse/`) berisi wajah
subjek, sehingga tidak di-push. Simpan di Google Drive tim.

## Perangkat dan kabel

| Komponen | Sambungan |
| --- | --- |
| ESP32-CAM (AI Thinker, OV2640) | `U0T` → DevKit `GPIO 16` (RX2), `GND` → `GND`. Beri 5V tersendiri ≥ 1 A, GND tetap disatukan |
| HC-SR04 | `TRIG` → `GPIO 18`, `ECHO` → `GPIO 19` lewat pembagi tegangan 1 kΩ / 2 kΩ |
| LDR (modul 4 pin) | `AO` → `GPIO 34`, `VCC` → 3,3V. Pakai pin AO, bukan DO |
| OLED 0,96" I2C | `SDA` → `GPIO 21`, `SCL` → `GPIO 22`, alamat `0x3C` |
| LED | `GPIO 26` (proses), `GPIO 27` (terkirim / perawat menuju), `GPIO 32` (LED redup hangat ke area tangan), masing-masing lewat 220 Ω |

Mengambil daya ESP32-CAM dari pin VIN DevKit membuat kamera restart (brownout) begitu Wi-Fi
kamera aktif.

## Menjalankan

Butuh VS Code + extension PlatformIO, dan Python 3 untuk dashboard. Perintah `pio` di bawah bisa
diganti tombol Build/Upload PlatformIO di VS Code.

### 1. Upload firmware ESP32-CAM

Pasang ESP32-CAM di shield USB-nya, lalu:

```powershell
pio run -d firmware_cam -e inference_cam -t upload
```

Setelah itu pindahkan ESP32-CAM ke rangkaian DevKit. Cabut kabel `U0T` saat upload ulang.

### 2. Upload firmware DevKit

```powershell
pio run -e devkit -t upload
```

### 3. Atur Wi-Fi DevKit

Wi-Fi tidak ditulis di kode. Kirim perintah lewat Serial Monitor (115200), atau lewat kotak
"Atur Wi-Fi" di UI pemantau (langkah 5):

| Perintah | Fungsi |
| --- | --- |
| `wifi` | Isi SSID lalu password (Wi-Fi 2,4 GHz) |
| `wifi kamera` | Sambung ke hotspot ESP32-CAM dan pakai broker lokal di laptop |
| `broker lokal` / `broker <host>` | Ganti broker MQTT (bawaan `broker.hivemq.com`) |
| `kasur <nama>` | Ganti nomor kasur, misal `kasur Kasur-3` |
| `info` | Tampilkan status Wi-Fi, MQTT, dan gate |
| `lupa` | Hapus Wi-Fi tersimpan |

### 4. Jalankan dashboard

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r dashboard\requirements.txt
.venv\Scripts\python.exe dashboard\web_app.py
```

Buka `http://127.0.0.1:5050`, tab **Koneksi**, isi alamat broker, lalu **Hubungkan**.
Tanpa alat, pakai **Mode Uji Coba** untuk mensimulasikan panggilan. Salin `.env.example` menjadi
`.env` untuk broker, Telegram, dan Gemini (`.env` tidak ikut di-commit).

Ada dua cara menyambungkan alat dan dashboard:

| Mode | DevKit | Broker | Laptop |
| --- | --- | --- | --- |
| Internet | Wi-Fi rumah 2,4 GHz | `broker.hivemq.com` | Wi-Fi mana saja yang ada internet |
| Tanpa internet | `wifi kamera` (hotspot `SignCare-CAM`) | Broker lokal: `.venv\Scripts\python.exe dashboard\local_broker.py`, isi `localhost` di dashboard | Tersambung ke `SignCare-CAM`, izinkan Python di Windows Firewall |

Di mode tanpa internet, Telegram dan Gemini tidak jalan, kecuali laptop mendapat internet dari
jalur lain (USB tethering HP atau kabel LAN).

### 5. Pantau perangkat (opsional)

Dengan USB DevKit tersambung ke laptop:

```powershell
.venv\Scripts\python.exe firmware_cam\tools\hw_monitor.py
```

Buka `http://localhost:8765`: label dari kamera, jarak HC-SR04, LDR, OLED, status MQTT, pratinjau
kamera dengan slider setelan, dan kotak perintah DevKit. Tutup UI ini sebelum upload ke DevKit,
karena port USB-nya dipakai.

## Protokol

**UART (ESP32-CAM → DevKit), 115200 baud:** satu baris per frame, `#<Label>,<confidence>\n`,
misalnya `#Toilet,0.91`. Baris tanpa `#` (log boot) diabaikan. `#CAM_ERR,0.00` berarti kamera gagal.

**MQTT:**

| Topik | Arah | Isi |
| --- | --- | --- |
| `signcare/bed/{id}/call` | Kasur → dashboard | `label`, `priority`, `confidence`, `distance_cm`, `ldr_raw`, `led_assist`, `timestamp_ms` |
| `signcare/bed/{id}/status` | Kasur → dashboard | Status online dan sensor tiap 5 detik. LWT `online: false` saat node putus |
| `signcare/bed/{id}/ack` | Dashboard → kasur | `{"action": "Menuju", ...}`, OLED menampilkan "Perawat sedang menuju" |

## Aturan deteksi (DevKit)

| Kelas | Prioritas | Syarat panggilan terkirim |
| --- | --- | --- |
| Tolong | Tinggi | 6 frame berturut-turut dengan confidence > 0,90, langsung terkirim |
| Sakit | Sedang | 3 frame berturut-turut (confidence ≥ 0,50), lalu tahan pose 2 detik |
| Toilet | Biasa | 3 frame berturut-turut (confidence ≥ 0,50), lalu tahan pose 2 detik |
| Netral | - | Tidak memanggil |

- Isyarat hanya diproses jika HC-SR04 membaca 20–70 cm. Tolong dengan confidence > 0,92 tetap lolos.
  Untuk uji A/B, ubah `ENABLE_HCSR04_GATE` di `src/main.cpp`.
- Menurunkan tangan sebelum 2 detik membatalkan panggilan.
- Setelah terkirim, pasien harus kembali ke Netral sebelum bisa memanggil lagi.
- Wi-Fi atau broker putus: OLED menampilkan "KONEKSI TERPUTUS — TEKAN BEL RS".

## Model

FOMO MobileNetV2 0.35, input 96×96 grayscale (squash), 60 cycle, learning rate 0,001, export int8
+ EON. Dataset v3: 320 foto (4 orang × 4 kelas × 20 foto, berbaring, kondisi terang).

| Diuji pada | Akurasi | Precision | Recall | F1 |
| --- | --- | --- | --- | --- |
| P1 | 52,50% | 0,96 | 0,37 | 0,53 |
| P2 | 55,00% | 0,83 | 0,40 | 0,54 |
| P3 | 53,75% | 0,72 | 0,48 | 0,58 |
| P4 | 88,75% | 0,98 | 0,85 | 0,91 |
| **Rata-rata** | **62,5%** | **0,87** | **0,53** | **0,64** |

Evaluasi leave-one-person-out: tiap fold dilatih pada 3 orang dan diuji pada 80 foto asli orang
ke-4. Model final dilatih pada keempat orang. Waktu proses di ESP32-CAM sekitar 850 ms per frame.

## Status

- Sudah jalan: inferensi di ESP32-CAM, UART ke DevKit, panggilan MQTT ke dashboard, balasan
  "Menuju" ke OLED.
- Belum: uji alur penuh dengan isyarat asli, alarm palsu per jam, uji A/B HC-SR04, uji kondisi
  gelap, latensi end-to-end, validasi dengan perawat dan pengguna BISINDO.
- Halaman pratinjau kamera hanya untuk pengujian. Untuk alat final, set `PREVIEW_WIFI 0` di
  `firmware_cam/src/inference_cam/main.cpp` agar gambar tidak keluar dari ESP32-CAM.

## Tim

| Nama | Peran |
| --- | --- |
| Yuma Hazza Yuditama | Dashboard nurse station, LLM, integrasi end-to-end |
| Raffie Aditya Akbar | Firmware node kasur (ESP32 DevKit) |
| Syuraih Umar Khotthob | Dataset, model Edge Impulse, firmware ESP32-CAM, evaluasi |
| Reynaldi Bertinus Hutagaol | Rangkaian fisik, rigging uji, validasi pengguna |
