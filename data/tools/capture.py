"""SignCare - perekam dataset dari ESP32-CAM (mode rekam, env `capture`).

Laptop harus satu jaringan dengan ESP32-CAM:
  - mode hotspot: konek ke Wi-Fi "SignCare-CAM" (password signcare123), host 192.168.4.1
  - mode Wi-Fi rumah: laptop di Wi-Fi yang sama, pakai --host <IP dari Serial/halaman>

Contoh:
    # rekam SEMUA 6 pose berurutan untuk satu kondisi (dipandu, ada bunyi beep)
    python data/tools/capture.py session --person P1 --posture berbaring \
        --lighting terang --distance 60

    # sama, tapi jalan sendiri tanpa tekan Enter (cocok kalau merekam sendirian)
    python data/tools/capture.py session --person P1 --posture berbaring \
        --lighting terang --distance 60 --auto

    # rekam satu pose saja
    python data/tools/capture.py shoot --person P1 --posture berbaring \
        --lighting terang --distance 60 --label Toilet --count 10

    # lihat sebaran dataset (per kelas / subjek / posisi / cahaya)
    python data/tools/capture.py summary

Setiap foto disimpan ke data/images/img_XXXX.jpg dan menambah satu baris di
data/dataset_metadata.csv (format PRD 5.3 + kolom tambahan `lighting`).
Hanya library bawaan Python, tidak perlu pip install.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

try:
    import winsound  # hanya ada di Windows
except ImportError:  # pragma: no cover
    winsound = None

DATA_DIR = Path(__file__).resolve().parent.parent
IMG_DIR = DATA_DIR / "images"
CSV_PATH = DATA_DIR / "dataset_metadata.csv"

LABELS = ["Netral", "Tolong", "Toilet", "Sakit"]
PERSONS = ["P1", "P2", "P3", "P4"]
POSTURES = ["berbaring", "setengah_duduk"]
LIGHTINGS = ["terang", "gelap", "gelap_led"]

# Panduan singkat pose v3 (kesepakatan tim 2026-12-11, lengkapnya di data/README.md).
# Belum divalidasi BISINDO. Kamera di samping KANAN pasien (kepala di kiri frame).
POSE_GUIDE = {
    "Netral": "TIDAK berisyarat, tangan TERLIHAT. Ganti-ganti: tangan di selimut/perut, "
              "garuk kepala, pegang HP, betulin selimut, usap wajah, tangan terlipat",
    "Tolong": "Satu lengan MENYILANG ke dada, tangan di dekat PUNDAK seberang. Jempol + "
              "telunjuk bentuk CEKLIS, jari lain mengepal. PUNGGUNG tangan menghadap kamera",
    "Toilet": "Satu tangan: JEMPOL + KELINGKING diangkat, telunjuk ditekuk ke atas jempol, "
              "jari tengah + manis mengepal",
    "Sakit": "Lengan diangkat, tangan ditekuk, TELUNJUK menunjuk DAHI, jari lain mengepal",
}
ONE_HAND = {"Tolong", "Toilet", "Sakit"}

# Kolom PRD 5.3, ditambah `lighting` supaya metrik #6 (terang vs gelap vs gelap+LED)
# bisa dihitung walau ldr_raw kosong (ESP32-CAM tidak punya pin ADC1 bebas untuk LDR).
COLUMNS = [
    "image_id", "timestamp", "person_id", "posture_bed", "distance_cm",
    "ldr_raw", "led_assist", "label", "lighting",
]

NET_ERRORS = (urllib.error.URLError, OSError, ValueError)


# ---------------------------------------------------------------- util

def beep(kind: str, enabled: bool) -> None:
    """start = nada tinggi (mulai foto), end = dua nada rendah (selesai), tick = hitung mundur."""
    if not enabled or winsound is None:
        return
    try:
        if kind == "tick":
            winsound.Beep(880, 120)
        elif kind == "start":
            winsound.Beep(1320, 350)
        elif kind == "end":
            winsound.Beep(660, 200)
            winsound.Beep(440, 300)
    except RuntimeError:
        pass


def countdown(seconds: int, sound: bool, text: str = "mulai dalam") -> None:
    for s in range(seconds, 0, -1):
        print(f"   {text} {s}...", flush=True)
        if s <= 3:
            beep("tick", sound)
            time.sleep(0.88)
        else:
            time.sleep(1)


def read_rows() -> list[dict]:
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def next_index(rows: list[dict]) -> int:
    nums = [0]
    for r in rows:
        stem = Path(r["image_id"]).stem  # img_0042
        if stem.startswith("img_") and stem[4:].isdigit():
            nums.append(int(stem[4:]))
    for p in IMG_DIR.glob("img_*.jpg"):  # jaga-jaga file ada tapi baris CSV hilang
        if p.stem[4:].isdigit():
            nums.append(int(p.stem[4:]))
    return max(nums) + 1


def grab_jpeg(host: str, timeout: float = 5.0) -> bytes:
    url = f"http://{host}/capture?t={int(time.time() * 1000)}"
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        data = resp.read()
    if not data.startswith(b"\xff\xd8"):
        raise ValueError("respons bukan JPEG")
    return data


def flash_level(host: str, level: int | None = None) -> int:
    """Set (kalau level diisi) lalu kembalikan level flash ESP32-CAM saat ini."""
    q = "" if level is None else f"?level={level}"
    with urllib.request.urlopen(f"http://{host}/flash{q}", timeout=5) as resp:
        return int(resp.read().decode().strip() or 0)


# ---------------------------------------------------------------- inti rekam

def prepare(a: argparse.Namespace) -> int | None:
    """Cek kamera, atur flash, cek resolusi. Kembalikan nilai led_assist, None kalau gagal."""
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        flash = flash_level(a.host, a.flash)
        if a.flash is not None:
            time.sleep(0.8)  # beri waktu auto-exposure menyesuaikan
        grab_jpeg(a.host)  # cek koneksi + buang frame basi
    except NET_ERRORS as e:
        print(f"[!] Tidak bisa ambil foto dari http://{a.host} : {e}")
        print("    Pastikan laptop satu jaringan dengan ESP32-CAM (hotspot 'SignCare-CAM').")
        return None

    try:
        with urllib.request.urlopen(f"http://{a.host}/status", timeout=5) as resp:
            frame = json.loads(resp.read().decode()).get("frame", "?")
    except NET_ERRORS:
        frame = "?"
    if frame != "320x240":
        print(f"[!] Resolusi kamera {frame}, bukan 320x240. Dataset sebaiknya seragam:")
        print("    pilih QVGA di halaman preview dulu.")
        if not a.allow_any_frame:
            return None

    if a.led_assist is not None:
        led = a.led_assist
    else:
        led = int(a.lighting == "gelap_led" or flash > 0)
    if flash > 0:
        print(f"   flash menyala (level {flash}/255) -> led_assist={led}")
    return led


def finish(a: argparse.Namespace) -> None:
    if a.flash is not None and a.flash > 0 and not a.keep_flash:
        try:
            flash_level(a.host, 0)
        except NET_ERRORS:
            print("   [!] gagal mematikan flash, matikan dari halaman preview")


def burst(a: argparse.Namespace, label: str, count: int, led: int) -> list[str]:
    """Ambil `count` foto berturut-turut. Kembalikan nama file yang tersimpan."""
    rows = read_rows()
    idx = next_index(rows)
    new_file = not CSV_PATH.exists()
    saved: list[str] = []
    beep("start", a.sound)
    with CSV_PATH.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if new_file:
            w.writeheader()
        for i in range(count):
            try:
                jpg = grab_jpeg(a.host)
            except NET_ERRORS as e:
                print(f"   [!] foto {i + 1} gagal: {e}")
                continue
            name = f"img_{idx:04d}.jpg"
            (IMG_DIR / name).write_bytes(jpg)
            w.writerow({
                "image_id": name,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "person_id": a.person,
                "posture_bed": a.posture,
                "distance_cm": a.distance,
                "ldr_raw": "" if a.ldr is None else a.ldr,
                "led_assist": led,
                "label": label,
                "lighting": a.lighting,
            })
            f.flush()
            print(f"   [{i + 1}/{count}] {name} ({len(jpg) // 1024} KB)")
            idx += 1
            saved.append(name)
            if i < count - 1:
                time.sleep(a.interval)
    beep("end", a.sound)
    return saved


def undo(names: list[str]) -> None:
    """Hapus foto + baris CSV dari sesi yang baru diambil (untuk 'ulang pose')."""
    drop = set(names)
    rows = [r for r in read_rows() if r["image_id"] not in drop]
    with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    for n in names:
        (IMG_DIR / n).unlink(missing_ok=True)
    print(f"   {len(names)} foto dihapus.")


# ---------------------------------------------------------------- perintah

def header(a: argparse.Namespace, label: str) -> None:
    print(f"\n== {label} | {a.person} | {a.posture} | {a.lighting} | {a.distance} cm ==")


def cmd_shoot(a: argparse.Namespace) -> int:
    led = prepare(a)
    if led is None:
        return 1
    header(a, a.label)
    print(f"   {POSE_GUIDE[a.label]}")
    print(f"   {a.count} foto, jeda {a.interval}s. Tahan pose, geser sedikit antar foto.")
    countdown(a.countdown, a.sound)
    saved = burst(a, a.label, a.count, led)
    finish(a)
    print(f"   selesai: {len(saved)} foto tersimpan. Total baris CSV: {len(read_rows())}")
    return 0 if saved else 1


def ask(prompt: str) -> str:
    try:
        return input(prompt).strip().lower()
    except EOFError:
        return "q"


def cmd_session(a: argparse.Namespace) -> int:
    labels = a.labels or LABELS
    led = prepare(a)
    if led is None:
        return 1

    # Rencana: setiap pose satu tangan dibagi dua (kanan lalu kiri) kalau --split-hands
    plan: list[tuple[str, int, str]] = []
    for lb in labels:
        n = a.netral_count if lb == "Netral" else a.count
        if a.split_hands and lb in ONE_HAND:
            plan.append((lb, (n + 1) // 2, "tangan KANAN"))
            plan.append((lb, n // 2, "tangan KIRI"))
        else:
            plan.append((lb, n, ""))

    total = sum(n for _, n, _ in plan)
    print(f"\nSesi {a.person} | {a.posture} | {a.lighting} | {a.distance} cm")
    print(f"{len(plan)} langkah, {total} foto. Mode: "
          + ("otomatis (tanpa Enter)" if a.auto else "dipandu (tekan Enter tiap pose)"))
    print("Bunyi: tit-tit-tit = hitung mundur, TIIT = mulai foto, tuut-tuut = selesai.")

    done: Counter = Counter()
    step = 0
    while step < len(plan):
        lb, n, hand = plan[step]
        header(a, lb + (f" ({hand})" if hand else ""))
        print(f"   {POSE_GUIDE[lb]}")
        print(f"   langkah {step + 1}/{len(plan)}, {n} foto")

        if a.auto:
            countdown(a.rest, a.sound, "siapkan pose, mulai dalam")
        else:
            c = ask("   [Enter] mulai  [s] lewati  [q] keluar > ")
            if c == "q":
                break
            if c == "s":
                step += 1
                continue
            countdown(a.countdown, a.sound)

        saved = burst(a, lb, n, led)
        done[lb] += len(saved)

        if not a.auto:
            c = ask("   [Enter] lanjut  [u] ulang pose ini  [q] keluar > ")
            if c == "u":
                undo(saved)
                done[lb] -= len(saved)
                continue  # ulangi langkah yang sama
            if c == "q":
                break
        step += 1

    finish(a)
    print("\n== Ringkasan sesi ==")
    for lb in labels:
        print(f"   {lb:16s} {done[lb]} foto")
    print(f"   Total baris CSV sekarang: {len(read_rows())}")
    return 0


def cmd_summary(a: argparse.Namespace) -> int:
    rows = read_rows()
    if not rows:
        print("Belum ada data.")
        return 0
    print(f"Total: {len(rows)} foto (target PRD: >= 150 baris)\n")
    for col in ["label", "person_id", "posture_bed", "lighting"]:
        c = Counter(r.get(col, "") for r in rows)
        print(f"{col}: " + ", ".join(f"{k}={v}" for k, v in sorted(c.items())))

    # cari kombinasi yang belum direkam sama sekali
    have = Counter((r["person_id"], r["posture_bed"], r.get("lighting", ""), r["label"])
                   for r in rows)
    missing = [(p, po, li, lb) for p in PERSONS for po in POSTURES
               for li in LIGHTINGS for lb in LABELS if have[(p, po, li, lb)] == 0]
    total = len(PERSONS) * len(POSTURES) * len(LIGHTINGS) * len(LABELS)
    print(f"\nKombinasi terisi: {total - len(missing)}/{total}")
    for m in missing[: a.show_missing]:
        print("  kosong: " + " | ".join(m))
    if len(missing) > a.show_missing:
        print(f"  ... dan {len(missing) - a.show_missing} lagi")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Perekam dataset SignCare dari ESP32-CAM")
    sub = ap.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--person", required=True, choices=PERSONS)
    common.add_argument("--posture", required=True, choices=POSTURES)
    common.add_argument("--lighting", required=True, choices=LIGHTINGS)
    common.add_argument("--distance", required=True, type=float,
                        help="jarak kamera-tangan (cm)")
    common.add_argument("--interval", type=float, default=0.7,
                        help="jeda antar foto (detik)")
    common.add_argument("--countdown", type=int, default=3)
    common.add_argument("--ldr", type=int, help="nilai LDR jika diukur dari ESP32 DevKit")
    common.add_argument("--led-assist", type=int, choices=[0, 1],
                        help="default: 1 jika lighting=gelap_led atau flash menyala")
    common.add_argument("--flash", type=int, choices=range(0, 256), metavar="0-255",
                        help="nyalakan LED flash ESP32-CAM di level ini selama sesi")
    common.add_argument("--keep-flash", action="store_true",
                        help="jangan matikan flash setelah selesai")
    common.add_argument("--host", default="192.168.4.1",
                        help="IP ESP32-CAM. Hotspot: 192.168.4.1; Wi-Fi rumah: lihat halaman")
    common.add_argument("--allow-any-frame", action="store_true",
                        help="tetap rekam walau resolusi bukan 320x240")
    common.add_argument("--no-sound", dest="sound", action="store_false",
                        help="matikan bunyi beep")

    s = sub.add_parser("shoot", parents=[common], help="rekam satu pose")
    s.add_argument("--label", required=True, choices=LABELS)
    s.add_argument("--count", type=int, default=10)
    s.set_defaults(func=cmd_shoot)

    se = sub.add_parser("session", parents=[common],
                        help="rekam semua pose berurutan untuk satu kondisi")
    se.add_argument("--count", type=int, default=10,
                    help="foto per kelas (pose satu tangan dibagi kanan/kiri)")
    se.add_argument("--netral-count", type=int, default=10,
                    help="foto untuk Netral")
    se.add_argument("--labels", nargs="+", choices=LABELS,
                    help="hanya pose tertentu (default semua 6)")
    se.add_argument("--auto", action="store_true",
                    help="jalan sendiri tanpa tekan Enter (untuk rekam sendirian)")
    se.add_argument("--rest", type=int, default=8,
                    help="mode --auto: detik untuk ganti pose (default 8)")
    se.add_argument("--no-split-hands", dest="split_hands", action="store_false",
                    help="jangan bagi pose satu tangan jadi kanan/kiri")
    se.set_defaults(func=cmd_session)

    m = sub.add_parser("summary", help="lihat sebaran dataset")
    m.add_argument("--show-missing", type=int, default=15)
    m.set_defaults(func=cmd_summary)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
