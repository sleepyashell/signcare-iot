# Data & Model SignCare (`data/`)

## Bagian 1: Rekam dataset

Acuan: `PRD.md` Bagian 3.1, 5.3, 6.1.

### Isi folder

| Path | Isi |
| :--- | :--- |
| `tools/capture.py` | Perekam foto dari ESP32-CAM + penulis `dataset_metadata.csv` |
| `images/` | Foto JPEG 320x240 hasil rekam (`img_0001.jpg`, ...) |
| `dataset_metadata.csv` | 1 baris per foto, kolom PRD 5.3 + `lighting` |

Kolom `lighting` (`terang` / `gelap` / `gelap_led`) adalah tambahan dari PRD 5.3.
Kolom ini perlu karena ESP32-CAM tidak punya pin ADC1 bebas untuk LDR (pin ADC2 tidak
bisa dipakai saat Wi-Fi menyala), jadi `ldr_raw` biasanya kosong. Kalau ESP32 DevKit
plus LDR sudah terpasang, isi `ldr_raw` lewat `--ldr`.

### Langkah rekam

1. Buka folder `firmware_cam/` sebagai project di PlatformIO, lalu upload env `capture`.
2. Sambungkan laptop ke Wi-Fi **`SignCare-CAM`** (password `signcare123`).
3. Buka `http://192.168.4.1` di browser untuk mengatur posisi kamera. Tangan harus
   masuk ke kotak hijau.
4. Jalankan dari folder `signcare-iot/`. Perintah `session` merekam **semua 4 pose
   berurutan** untuk satu kondisi, lengkap dengan panduan pose dan bunyi beep. Pose satu
   tangan otomatis dibagi dua: tangan kanan lalu tangan kiri.

```powershell
python data/tools/capture.py session --person P1 --posture berbaring --lighting terang --distance 60
```

   - Mode dipandu (default): tekan Enter tiap pose. Setelah selesai, `u` = ulang pose itu
     (foto barusan dihapus), `s` = lewati, `q` = keluar.
   - `--auto`: jalan sendiri tanpa Enter, ada jeda 8 detik (`--rest`) untuk ganti pose.
     Cocok kalau merekam sendirian.
   - Default **10 foto per kelas, termasuk Netral**, jadi **40 foto per sesi**. `Toilet`
     dibagi 5 tangan kanan + 5 tangan kiri. Ubah lewat `--count` dan `--netral-count`.
   - Hanya pose tertentu: `--labels Tolong Sakit`. Satu pose saja: perintah `shoot --label ...`.

5. Cek kombinasi yang masih kosong:

```powershell
python data/tools/capture.py summary
```

### Protokol (PRD 6.1)

- Lakukan di atas **kasur atau matras**. Kamera dipasang di rigging/tiang dengan jarak
  **50–80 cm**, latar bantal dan selimut.
- **Subjek:** P1–P4 (Yuma, Adit, Umar, Rey). Catat pemetaan nama ke ID di luar repo.
  Setiap subjek harus memberi persetujuan sebelum direkam.
- **Posisi:** `berbaring` (telentang atau miring ringan) dan `setengah_duduk`.
- **Cahaya:** `terang`, `gelap` (lampu kamar mati, tanpa LED), `gelap_led` (LED redup
  hangat menyala ke area tangan).
- **Variasi dalam satu sesi:** geser sedikit posisi tangan, sudut, dan jarak di antara
  foto. Pakai tangan kanan dan kiri. Ganti baju/selimut di sesi berbeda. Semua ini supaya
  model tidak menghafal latar.
- **Netral wajib beragam:** tangan diam di atas selimut, garuk kepala, betulin selimut,
  pegang HP, mengusap wajah, mengubah posisi tidur. Kelas ini yang paling menentukan
  jumlah alarm palsu.

### Target jumlah

Satu sesi = 4 kelas × 10 foto = **40 foto** (sekitar 2–3 menit dengan `--auto`).

- **Minimal:** 1 sesi per subjek → 4 × 40 = **160 foto**, sudah di atas syarat 150 baris.
- **Disarankan:** 6 sesi per subjek (2 posisi × 3 cahaya) → 4 × 6 × 40 = **960 foto**.
  Model jauh lebih tahan perubahan posisi dan cahaya kalau datanya bervariasi.

### Pose v3 (kesepakatan tim 2026-12-11, 4 kelas)

Kelas: **`Netral`, `Tolong`, `Toilet`, `Sakit`** (menggantikan 6 kelas di PRD 3.1).
Dataset v1 (pose belum seragam, kamera berbeda tiap orang) dipindah ke
`data/pilot/2026-12-11_v1/` dengan awalan `v1_`. Hasil LOPO v1 hanya ±40–47% karena
bentuk pose dan sudut kamera berbeda antar orang, jadi **v3 wajib seragam untuk semua
subjek**.

Status: **bentuk pose belum divalidasi ke pengguna Tuli / BISINDO.** Validasi menyusul
lewat wawancara Rey (metrik #7). Laporan wajib menyebut ini sebagai keterbatasan.

#### Posisi kamera (sama untuk semua subjek)

- Kamera di **samping kanan pasien**, sehingga kepala pasien ada di **sisi kiri frame**
  (seperti sesi P1/P2 v1).
- Jarak, tinggi, dan sudut kamera **ditandai** di kasur/tiang supaya sama di setiap sesi.
- Frame mencakup kepala sampai perut, dan tangan yang diangkat ke dahi tidak terpotong.

#### Bentuk pose

| Kelas | Cara melakukan | Ciri utama di kamera | Hindari |
| :--- | :--- | :--- | :--- |
| `Tolong` | **Satu lengan menyilang ke dada**, tangan di dekat **pundak seberang**. **Jempol dan telunjuk membentuk ceklis**, jari lain mengepal. **Punggung tangan menghadap kamera** | Lengan melintang dada, tangan di pundak | Tangan turun ke perut atau telapak menempel di dada, karena mirip `Netral` |
| `Toilet` | Satu tangan: **jempol dan kelingking diangkat**, telunjuk ditekuk ke atas jempol, jari tengah dan manis mengepal | Satu tangan terangkat dengan dua jari tegak di ujung kiri-kanan | Kelingking atau jempol tidak terlihat jelas dari kamera |
| `Sakit` | **Lengan diangkat, tangan ditekuk, telunjuk menunjuk dahi**, jari lain mengepal | Lengan terangkat, tangan di dahi | Telapak menempel di dahi (mirip usap wajah di `Netral`) |
| `Netral` | Tidak berisyarat, tapi **tangan terlihat**: tangan di selimut/perut, garuk kepala, pegang HP, betulin selimut, usap wajah, tangan terlipat | Apa saja selain 3 pose di atas | Tangan selalu di luar frame. Netral harus **paling beragam** |

`Tolong` adalah kelas prioritas tertinggi (pengganti `Darurat`), jadi aturan ≥6 frame dan
bypass HC-SR04 berlaku untuk `Tolong`.

Ambil **1 foto contoh per pose** dari sesi pertama dan bagikan ke semua subjek sebelum
mereka merekam, supaya bentuknya benar-benar sama.

### Aturan saat merekam

- Tahan pose dengan **jelas dan mantap**, karena di demo pasien harus menahannya 2 detik
  (*Hold-to-Confirm*).
- `Tolong`, `Toilet`, dan `Sakit` dibagi otomatis: **separuh tangan kanan, separuh
  tangan kiri**.
- Di antara foto, **geser sedikit** posisi tangan, sudut, dan jarak. Jangan kaku di satu
  titik, tapi bentuk pose tetap sama.
- Di posisi `berbaring`, lakukan pose seperti orang yang memang sedang berbaring.
- Kalau bisa, pakai baju yang warnanya kontras dengan kulit supaya tangan terlihat jelas.

### Pasangan yang paling rawan tertukar

1. `Toilet` dan `Tolong`: keduanya satu tangan dengan dua jari terbuka. Bedanya **letak
   tangan** (pundak seberang vs bebas di depan badan) dan **jari yang terbuka** (jempol +
   telunjuk vs jempol + kelingking). Detail jari kecil di 96×96, jadi letak tangan yang
   paling menentukan.
2. `Sakit` dan `Netral` (garuk kepala, usap wajah): keduanya tangan di kepala. Rekam Netral
   "garuk kepala" dan "usap wajah" dengan sengaja supaya model belajar bedanya.
3. `Tolong` dan `Netral` (tangan terlipat): pastikan tangan `Tolong` benar-benar di
   pundak, bukan di dada bawah.

## Bagian 2: Model, augmentasi, dan FOMO

Acuan: `PRD.md` Bagian 3.1, 4.2, dan 6.

### Spesifikasi Model Target (ESP32-CAM OV2640)
- **Arsitektur:** `MobileNetV1` ringan (*Depthwise Separable CNN*)
- **Resolusi Input:** `96 × 96` px (`RGB` 3 channel atau `Grayscale` 1 channel)
- **Width Multiplier (`alpha`):**
  - `0.10` *(rekomendasi awal — bobot INT8 sangat kecil, aman di SRAM/PSRAM ESP32-CAM)*
  - `0.25` *(opsi kapasitas lebih tinggi jika akurasi butuh ruang ekstra)*
- **4 Kelas Resmi:**
  - `0: Netral`
  - `1: Tolong`
  - `2: Toilet`
  - `3: Sakit`

### Uji Arsitektur Lokal (Tanpa Dataset)
```powershell
python data/model_arch.py --smoke-test --alpha 0.10 --channels 3
python data/model_arch.py --smoke-test --alpha 0.25 --channels 3
```

### Augmentasi & Benchmark 4-Fold LOPO (Anti-Leakage)
1. **Preview visual hasil augmentasi** (memastikan pose tangan tidak terpotong):
   ```powershell
   python data/augment.py --preview --out data/aug_preview.png
   ```
2. **Benchmark 4-Fold LOPO lokal** (`MobileNetV1Tiny`, bandingkan tanpa vs dengan augmentasi):
   ```powershell
   python data/train_lopo.py --no-augment --epochs 25
   python data/train_lopo.py --augment --epochs 25
   ```
3. **Export folder siap Edge Impulse Studio** (augmentasi *hanya* pada split `training/`):
   ```powershell
   python dataset/tools/export_ei.py --test-person P4 --augment-train 4
   ```

### Alur Object Detection (FOMO — Deteksi Kotak Tangan)
Untuk melatih **FOMO (`96 × 96`)** di Edge Impulse Studio agar model fokus ke posisi tangan (bukan latar/orang):
1. **Anotasi kotak tangan lokal** (hanya 240 foto aktif `Tolong`/`Toilet`/`Sakit`, kelas `Netral` otomatis dilewati):
   ```powershell
   python data/annotate_fomo.py
   ```
   Gunakan drag mouse + tombol `R` (salin kotak foto sebelumnya) & `Space` (lanjut).
2. **Export folder FOMO (`bounding_boxes.labels`)** dengan augmentasi kotak bebas *data leakage*:
   ```powershell
   # Untuk uji LOPO (test = P4, train = P1..P3 teraugmentasi 3x)
   python data/export_fomo.py --test-person P4 --augment-train 3 --preview

   # Untuk model final (semua P1..P4 masuk training)
   python data/export_fomo.py --augment-train 3
   ```
   Di Edge Impulse Studio: **Dashboard → Labeling method → Bounding boxes (object detection)**, lalu upload folder `dataset/edge_impulse_fomo/training/` dan `testing/`.

### Export ke ESP32-CAM
`data/model_arch.py` juga menyediakan `build_keras_mobilenetv1()` dan `export_tflite_int8()` untuk mengonversi model hasil training menjadi file `.tflite` terkuantisasi **INT8** serta header C++ (`g_signcare_model[]`) untuk TFLite Micro.
