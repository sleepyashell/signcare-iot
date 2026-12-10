# Arsitektur Model SignCare (`data/`)

Acuan: `PRD.md` Bagian 3.1, 4.2, dan 6.

## Spesifikasi Model Target (ESP32-CAM OV2640)
- **Arsitektur:** `MobileNetV1` ringan (*Depthwise Separable CNN*)
- **Resolusi Input:** `96 × 96` px (`RGB` 3 channel atau `Grayscale` 1 channel)
- **Width Multiplier (`alpha`):**
  - `0.10` *(rekomendasi awal — bobot INT8 sangat kecil, aman di SRAM/PSRAM ESP32-CAM)*
  - `0.25` *(opsi kapasitas lebih tinggi jika akurasi butuh ruang ekstra)*
- **6 Kelas Resmi:**
  1. `Netral`
  2. `Darurat`
  3. `Nyeri`
  4. `Minum`
  5. `Toilet`
  6. `Panggil_Perawat`

## Uji Arsitektur Lokal (Tanpa Dataset)
```powershell
python data/model_arch.py --smoke-test --alpha 0.10 --channels 3
python data/model_arch.py --smoke-test --alpha 0.25 --channels 3
```

## Export ke ESP32-CAM
`data/model_arch.py` juga menyediakan `build_keras_mobilenetv1()` dan `export_tflite_int8()` untuk mengonversi model hasil training menjadi file `.tflite` terkuantisasi **INT8** serta header C++ (`g_signcare_model[]`) untuk TFLite Micro.
