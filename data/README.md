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

### Pose v2 (ditentukan tim, 4 kelas)

Kelas disepakati tim: **`Netral`, `Tolong`, `Toilet`, `Sakit`**. Ini menggantikan 6 kelas
di PRD 3.1 (`Darurat`, `Nyeri`, `Minum`, `Panggil_Perawat` dihapus atau digabung), jadi
PRD, firmware DevKit, dan dashboard perlu ikut diubah.

Status: **bentuk pose belum divalidasi ke pengguna Tuli / BISINDO.** Validasi menyusul
lewat wawancara Rey (metrik #7). Kalau ada pose yang diganti, rekam ulang **hanya kelas
itu**. Laporan wajib menyebut ini sebagai keterbatasan.

Syarat PRD: bisa dikenali dari **1 frame diam 96x96 px**, dan **bentuk antarkelas
berbeda jelas**. Di 96x96 dari jarak 50–80 cm, detail jari hampir hilang. Karena itu
tiap pose dibedakan dari **siluet besar**: jumlah tangan, tinggi tangan, dan tangan
bersilang atau tidak.

| Kelas | Cara melakukan | Ciri utama di kamera | Hindari |
| :--- | :--- | :--- | :--- |
| `Tolong` | **Dua lengan menyilang membentuk X** di depan dada, kedua tangan mengepal | Dua tangan, bersilang, di dada | Silangan terlalu rendah (di perut), nanti mirip tangan terlipat santai |
| `Sakit` | **Kedua telunjuk saling menunjuk** (ujung hampir bersentuhan) di depan dada, jari lain mengepal | Dua tangan, **tidak** bersilang, ada celah di tengah | Kedua tangan saling menempel atau bertumpuk |
| `Toilet` | **Kepalan satu tangan dengan kelingking diangkat** (gestur "mau pipis" yang umum di Indonesia), di depan dada | Satu tangan setinggi dada, mengepal, ada satu jari tegak | Mengangkat telunjuk, karena mirip `Sakit` |
| `Netral` | Tidak berisyarat: tangan di atas selimut, garuk kepala, betulin selimut, pegang HP, usap wajah, ganti posisi tidur, tangan terlipat santai di perut | Apa saja selain 3 pose di atas | Diam saja di satu posisi. Netral harus **paling beragam** |

`Tolong` adalah kelas prioritas tertinggi (pengganti `Darurat`), jadi aturan
*Hold-to-Confirm* yang lebih ketat untuk Darurat berlaku untuk `Tolong`.

### Aturan saat merekam

- Tahan pose dengan **jelas dan mantap**, karena di demo pasien harus menahannya 2 detik
  (*Hold-to-Confirm*).
- Untuk `Toilet` (satu tangan), rekam **separuh dengan tangan kanan dan separuh dengan
  tangan kiri**.
- Di antara foto dalam satu sesi, **geser sedikit** posisi, sudut, dan jarak. Jangan kaku
  di satu titik.
- Tangan harus selalu masuk **kotak hijau** di preview.
- Di posisi `berbaring`, lakukan pose seperti orang yang memang sedang berbaring. Jangan
  sampai bangun duduk.

### Pasangan yang paling rawan tertukar

1. `Sakit` dan `Tolong`: sama-sama dua tangan di dada. Bedanya bersilang atau tidak.
2. `Tolong` dan `Netral` (tangan terlipat santai): bedanya silangan X tinggi di dada
   dengan kepalan, vs lengan terlipat rendah di perut. Rekam Netral "tangan terlipat"
   dengan sengaja supaya model belajar bedanya.
3. `Toilet` dan `Sakit`: sama-sama jari tegak di dada. Bedanya satu tangan vs dua tangan,
   dan kelingking vs telunjuk.

**Uji kecil dulu sebelum rekam semua orang:** rekam 1 subjek, 4 kelas, kondisi terang,
10 foto per kelas (1 sesi). Latih model di Edge Impulse, lalu lihat confusion matrix.
Kalau ada pasangan di atas yang saling tertukar lebih dari ~20%, ubah bentuk salah satu
pose dulu.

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
