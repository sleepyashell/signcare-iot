# Dataset SignCare (bagian Umar)

Acuan: `PRD.md` Bagian 3.1, 5.3, 6.1.

## Isi folder

| Path | Isi |
| :--- | :--- |
| `tools/capture.py` | Perekam foto dari ESP32-CAM + penulis `dataset_metadata.csv` |
| `images/` | Foto JPEG 320x240 hasil rekam (`img_0001.jpg`, ...) |
| `dataset_metadata.csv` | 1 baris per foto, kolom PRD 5.3 + `lighting` |

Kolom `lighting` (`terang` / `gelap` / `gelap_led`) adalah tambahan dari PRD 5.3.
Kolom ini perlu karena ESP32-CAM tidak punya pin ADC1 bebas untuk LDR (pin ADC2 tidak
bisa dipakai saat Wi-Fi menyala), jadi `ldr_raw` biasanya kosong. Kalau ESP32 DevKit
plus LDR sudah terpasang, isi `ldr_raw` lewat `--ldr`.

## Langkah rekam

1. Buka folder `firmware_cam/` sebagai project di PlatformIO, lalu upload env `capture`.
2. Sambungkan laptop ke Wi-Fi **`SignCare-CAM`** (password `signcare123`).
3. Buka `http://192.168.4.1` di browser untuk mengatur posisi kamera. Tangan harus
   masuk ke kotak hijau.
4. Jalankan dari folder `signcare-iot/`. Perintah `session` merekam **semua 6 pose
   berurutan** untuk satu kondisi, lengkap dengan panduan pose dan bunyi beep. Pose satu
   tangan otomatis dibagi dua: tangan kanan lalu tangan kiri.

```powershell
python data/tools/capture.py session --person P1 --posture berbaring --lighting terang --distance 60
```

   - Mode dipandu (default): tekan Enter tiap pose. Setelah selesai, `u` = ulang pose itu
     (foto barusan dihapus), `s` = lewati, `q` = keluar.
   - `--auto`: jalan sendiri tanpa Enter, ada jeda 8 detik (`--rest`) untuk ganti pose.
     Cocok kalau merekam sendirian.
   - Default 15 foto per pose dan 30 foto untuk Netral (`--count`, `--netral-count`).
   - Hanya pose tertentu: `--labels Minum Toilet`. Satu pose saja: perintah `shoot --label ...`.

5. Cek kombinasi yang masih kosong:

```powershell
python data/tools/capture.py summary
```

## Protokol (PRD 6.1)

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

4 subjek × 2 posisi × 3 cahaya × 6 kelas = **144 kombinasi**. Jika tiap kombinasi
direkam **6–10 foto**, hasilnya sekitar 860–1440 foto, jauh di atas syarat 150 baris.
Untuk `Netral`, rekam dua kali lipat karena variasinya paling banyak.

Satu sesi `--count 10` makan waktu kira-kira 10 detik, jadi satu subjek selesai dalam
sekitar 30–45 menit.

## Pose v1 (ditentukan tim)

Status: **versi 1, ditentukan tim untuk rekam dataset dulu.** Validasi ke pengguna Tuli
BISINDO menyusul lewat wawancara Rey (metrik #7). Kalau ada pose yang diganti, rekam
ulang **hanya kelas itu**. Pose ini **bukan** klaim isyarat BISINDO resmi, dan laporan
wajib menyebutnya sebagai keterbatasan.

Syarat PRD: bisa dikenali dari **1 frame diam 96x96 px**, dan **bentuk antarkelas
berbeda jelas**. Di 96x96 dari jarak 50–80 cm, detail jari hampir hilang. Karena itu
tiap pose dibedakan dari **siluet besar**: jumlah tangan, tinggi tangan (perut, dada,
mulut, atas kepala), dan tangan terbuka atau mengepal.

| Kelas | Cara melakukan | Ciri utama di kamera | Hindari |
| :--- | :--- | :--- | :--- |
| `Darurat` | **Dua lengan menyilang membentuk X** di depan dada, kedua tangan mengepal | Dua tangan, bersilang, di dada | Silangan terlalu rendah (di perut), nanti mirip tangan terlipat santai |
| `Nyeri` | **Kedua telunjuk saling menunjuk** (ujung hampir bersentuhan) di depan dada, jari lain mengepal | Dua tangan, **tidak** bersilang, ada celah di tengah | Kedua tangan saling menempel atau bertumpuk |
| `Minum` | **Satu tangan bentuk "C"** seperti memegang gelas, ditahan **di depan mulut** | Satu tangan setinggi mulut | Menutupi mulut atau wajah sepenuhnya |
| `Toilet` | **Kepalan satu tangan dengan kelingking diangkat** (gestur "mau pipis" yang umum di Indonesia), di depan dada | Satu tangan setinggi dada, mengepal, ada satu jari tegak | Mengangkat telunjuk, karena mirip `Nyeri` |
| `Panggil_Perawat` | **Telapak terbuka diangkat tinggi** di atas bahu/kepala, seperti angkat tangan di kelas | Satu tangan, posisi paling tinggi, jari terbuka | Tangan hanya setinggi wajah, nanti mirip `Minum` |
| `Netral` | Tidak berisyarat: tangan di atas selimut, garuk kepala, betulin selimut, pegang HP, usap wajah, ganti posisi tidur | Apa saja selain 5 pose di atas | Diam saja di satu posisi. Netral harus **paling beragam** |

### Aturan saat merekam

- Tahan pose dengan **jelas dan mantap**, karena di demo pasien harus menahannya 2 detik
  (*Hold-to-Confirm*).
- Untuk pose satu tangan, rekam **separuh dengan tangan kanan dan separuh dengan tangan kiri**.
- Di antara foto dalam satu sesi, **geser sedikit** posisi, sudut, dan jarak. Jangan kaku
  di satu titik.
- Tangan harus selalu masuk **kotak hijau** di preview.
- Di posisi `berbaring`, lakukan pose seperti orang yang memang sedang berbaring. Jangan
  sampai bangun duduk.

### Pasangan yang paling rawan tertukar

1. `Toilet` dan `Minum`: sama-sama satu tangan di dekat wajah/dada. Bedanya di tinggi
   tangan (mulut vs dada) dan bentuknya (C vs kepalan + kelingking).
2. `Nyeri` dan `Darurat`: sama-sama dua tangan di dada. Bedanya bersilang atau tidak.
3. `Panggil_Perawat` dan `Netral` (garuk kepala): tangan sama-sama di atas. Bedanya
   telapak terbuka menghadap kamera vs tangan menyentuh kepala.

**Uji kecil dulu sebelum rekam semua orang:** rekam 1 subjek, 6 kelas, kondisi terang,
sekitar 15–20 foto per kelas. Latih model di Edge Impulse, lalu lihat confusion matrix.
Kalau ada pasangan di atas yang saling tertukar lebih dari ~20%, ubah bentuk salah satu
pose dulu.
