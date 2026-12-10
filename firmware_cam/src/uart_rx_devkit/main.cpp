// SignCare - TES UART (kabel), sisi PENERIMA (ESP32 DevKit).
//
// Membaca Serial2 (RX2 = GPIO 16) dari U0T ESP32-CAM, lalu:
//   - baris diawali '#'  -> dicek formatnya "#LABEL,CONF" dan 6 kelas resmi, dicetak [rx]
//   - baris lain          -> log boot / sampah, dicetak [abaikan] (supaya kelihatan filternya jalan)
// Tiap 5 detik: statistik baris valid per detik.
// Ini firmware tes, bukan firmware node kasur final (itu bagian Adit di src/).

#include <Arduino.h>

#define RX2_PIN 16
#define TX2_PIN 17  // tidak dipakai, tapi Serial2 butuh pin TX

static const char *LABELS[] = {"Netral", "Darurat", "Nyeri", "Minum", "Toilet",
                               "Panggil_Perawat"};

static uint32_t okCount = 0, badCount = 0;

static bool validLabel(const char *s) {
  for (const char *l : LABELS)
    if (strcasecmp(s, l) == 0) return true;
  return false;
}

static void handleLine(char *line) {
  if (line[0] != '#') {
    if (line[0]) Serial.printf("[abaikan] %s\n", line);
    return;
  }
  char *comma = strchr(line, ',');
  if (!comma) {
    badCount++;
    Serial.printf("[rusak] %s\n", line);
    return;
  }
  *comma = 0;
  const char *label = line + 1;
  float conf = atof(comma + 1);
  if (!validLabel(label) || conf < 0.0f || conf > 1.0f) {
    badCount++;
    Serial.printf("[rusak] label=%s conf=%s\n", label, comma + 1);
    return;
  }
  okCount++;
  Serial.printf("[rx] %-16s conf %.2f\n", label, conf);
}

void setup() {
  Serial.begin(115200);
  Serial2.begin(115200, SERIAL_8N1, RX2_PIN, TX2_PIN);
  delay(300);
  Serial.println("\n[rx] SignCare tes UART - PENERIMA (DevKit), baca RX2 = GPIO 16");
  Serial.println("[rx] menunggu data dari ESP32-CAM...");
}

void loop() {
  static char buf[64];
  static size_t len = 0;
  static uint32_t lastStat = 0, lastOk = 0;

  while (Serial2.available()) {
    char c = Serial2.read();
    if (c == '\r') continue;
    if (c == '\n') {
      buf[len] = 0;
      handleLine(buf);
      len = 0;
    } else if (len < sizeof(buf) - 1) {
      buf[len++] = c;
    } else {
      len = 0;  // baris terlalu panjang = sampah
    }
  }

  uint32_t now = millis();
  if (now - lastStat >= 5000) {
    if (lastStat) {
      float rate = (okCount - lastOk) / ((now - lastStat) / 1000.0f);
      Serial.printf("[rx] --- %.1f data valid/detik, total %lu, rusak %lu %s\n", rate,
                    (unsigned long)okCount, (unsigned long)badCount,
                    okCount == lastOk ? "(BELUM ADA DATA: cek kabel U0T->16 & GND)" : "");
    }
    lastOk = okCount;
    lastStat = now;
  }
}
