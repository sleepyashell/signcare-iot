// SignCare - TES UART (kabel), sisi PENGIRIM (ESP32-CAM).
//
// Belum ada model Edge Impulse: firmware ini mengirim label PALSU berurutan
// (~5 frame/detik) lewat pin U0T, sesuai PRD 5.1: "#<LABEL>,<CONFIDENCE>\n".
//
// Kabel (PRD 4.2):
//   ESP32-CAM U0T  -> DevKit GPIO 16 (RX2)
//   ESP32-CAM GND  -- DevKit GND
//   ESP32-CAM 5V   <- DevKit VIN (cukup untuk tes di meja)
//
// U0T = jalur Serial yang sama dengan upload & Serial Monitor. Log boot ESP32 ikut
// keluar di sini; DevKit membuangnya karena tidak diawali '#'.
// CABUT kabel U0T dari DevKit saat upload firmware ke ESP32-CAM.

#include <Arduino.h>

#define STATUS_LED 33  // LED merah onboard, aktif LOW
static const uint32_t FRAME_MS = 200;

struct Step {
  const char *label;
  int frames;
  float baseConf;
};
static const Step SCRIPT[] = {
    {"Netral", 15, 0.85f}, {"Minum", 14, 0.91f},  {"Netral", 10, 0.86f},
    {"Darurat", 10, 0.95f}, {"Netral", 10, 0.84f}, {"Toilet", 14, 0.90f},
    {"Netral", 10, 0.87f}, {"Nyeri", 14, 0.89f},  {"Netral", 10, 0.85f},
    {"Panggil_Perawat", 14, 0.92f},
};
static const int SCRIPT_LEN = sizeof(SCRIPT) / sizeof(SCRIPT[0]);

void setup() {
  Serial.begin(115200);
  pinMode(STATUS_LED, OUTPUT);
  digitalWrite(STATUS_LED, HIGH);
  delay(300);
  // Baris tanpa '#' sengaja: DevKit harus mengabaikannya (uji filter boot-garbage)
  Serial.println("SignCare tes UART - PENGIRIM (ESP32-CAM, label palsu)");
}

void loop() {
  static int step = 0, frame = 0;
  const Step &s = SCRIPT[step];
  float conf = constrain(s.baseConf + random(-30, 31) / 1000.0f, 0.0f, 0.99f);
  Serial.printf("#%s,%.2f\n", s.label, conf);
  digitalWrite(STATUS_LED, !digitalRead(STATUS_LED));

  if (++frame >= s.frames) {
    frame = 0;
    step = (step + 1) % SCRIPT_LEN;
  }
  delay(FRAME_MS);
}
