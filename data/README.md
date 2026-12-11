# Arsitektur Model SignCare (`data/`)

Acuan: `PRD.md` Bagian 3.1, 4.2, dan 6.

## Spesifikasi Model Target (ESP32-CAM OV2640)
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

## Uji Arsitektur Lokal (Tanpa Dataset)
```powershell
python data/model_arch.py --smoke-test --alpha 0.10 --channels 3
python data/model_arch.py --smoke-test --alpha 0.25 --channels 3
```

## Augmentasi & Benchmark 4-Fold LOPO (Anti-Leakage)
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

## Alur Object Detection (FOMO — Deteksi Kotak Tangan)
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

## Export ke ESP32-CAM
`data/model_arch.py` juga menyediakan `build_keras_mobilenetv1()` dan `export_tflite_int8()` untuk mengonversi model hasil training menjadi file `.tflite` terkuantisasi **INT8** serta header C++ (`g_signcare_model[]`) untuk TFLite Micro.
