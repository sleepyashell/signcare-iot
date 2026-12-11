// SignCare - CEK SEMUA PERANGKAT di ESP32 DevKit (firmware tes, bukan firmware final).
//
// Pin sesuai PRD 4.2:
//   ESP32-CAM U0T -> GPIO 16 (RX2)      HC-SR04 TRIG -> 18, ECHO -> 19 (lewat pembagi tegangan)
//   LDR AO        -> GPIO 34            OLED SDA -> 21, SCL -> 22 (alamat 0x3C/0x3D)
//   LED indikator -> GPIO 26 / 27       LED redup hangat -> GPIO 32
//
// Saat boot: scan I2C, lalu tiap LED dinyalakan bergantian (lihat dengan mata).
// Tiap 2 detik: ringkasan UART, jarak HC-SR04, dan nilai LDR.
// Tiap 0,5 detik: satu baris "@{json}" untuk tools/hw_monitor.py (UI pemantau di browser).

#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

static Adafruit_SSD1306 oled(128, 64, &Wire, -1);
static bool oledOk = false;
static uint8_t oledAddr = 0x3C;

#define RX2_PIN 16
#define TX2_PIN 17
#define TRIG_PIN 18
#define ECHO_PIN 19
#define LDR_PIN 34
#define SDA_PIN 21
#define SCL_PIN 22
static const int LED_PINS[] = {26, 27, 32};
static const char *LED_NAMES[] = {"LED indikator 26", "LED indikator 27", "LED redup hangat 32"};

static uint32_t uartOk = 0, uartBad = 0;
static char lastLabel[24] = "-";
static float lastConf = 0;
static int i2cCount = 0;
static int ledOn = -1;

static bool oled_begin() {
  oledOk = oled.begin(SSD1306_SWITCHCAPVCC, oledAddr);
  Serial.printf("[OLED] init layar %s\n", oledOk ? "OK, layar harus menampilkan tulisan" : "GAGAL");
  if (oledOk) {
    oled.clearDisplay();
    oled.setTextColor(SSD1306_WHITE);
    oled.setTextSize(2);
    oled.setCursor(0, 0);
    oled.println("SignCare");
    oled.setTextSize(1);
    oled.println("cek perangkat");
    oled.display();
  }
  return oledOk;
}

static void scanI2C() {
  Wire.begin(SDA_PIN, SCL_PIN);
  int found = 0;
  bool oled = false;
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      Serial.printf("[I2C] perangkat di 0x%02X%s\n", a,
                    (a == 0x3C || a == 0x3D) ? "  <- OLED" : "");
      found++;
      if (a == 0x3C || a == 0x3D) { oled = true; oledAddr = a; }
    }
  }
  i2cCount = found;
  if (!found) Serial.println("[I2C] TIDAK ADA perangkat (cek SDA 21, SCL 22, VCC 3,3V, GND)");
  Serial.printf("[OLED] %s\n", oled ? "TERHUBUNG" : "TIDAK TERDETEKSI");
  if (oled && oled_begin()) {}
}

static void testLeds() {
  for (int i = 0; i < 3; i++) pinMode(LED_PINS[i], OUTPUT);
  for (int i = 0; i < 3; i++) {
    Serial.printf("[LED] %s nyala 1,5 detik...\n", LED_NAMES[i]);
    digitalWrite(LED_PINS[i], HIGH);
    delay(1500);
    digitalWrite(LED_PINS[i], LOW);
    delay(300);
  }
}

static float readDistanceCm() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(3);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  unsigned long us = pulseIn(ECHO_PIN, HIGH, 30000);  // maks ~5 m
  return us ? us / 58.0f : -1.0f;
}

static void pollUart() {
  static char buf[128];
  static size_t len = 0;
  while (Serial2.available()) {
    char c = Serial2.read();
    if (c == '\r') continue;
    if (c == '\n') {
      buf[len] = 0;
      if (buf[0] == '#' && strchr(buf, ',')) {
        uartOk++;
        char *comma = strchr(buf, ',');
        lastConf = atof(comma + 1);
        *comma = 0;
        strncpy(lastLabel, buf + 1, sizeof(lastLabel) - 1);
      } else if (len && buf[0] == '#') {
        uartBad++;
      } else if (!strncmp(buf, "[wifi]", 6) || !strncmp(buf, "[cam]", 5)) {
        // alamat pratinjau & perubahan setelan kamera diteruskan ke USB (dibaca hw_monitor.py);
        // log "[ei] ..." lain diabaikan
        Serial.printf("[esp32cam] %s\n", buf);
      }
      len = 0;
    } else if (len < sizeof(buf) - 1) {
      buf[len++] = c;
    } else {
      len = 0;
    }
  }
}

void setup() {
  Serial.begin(115200);
  Serial2.begin(115200, SERIAL_8N1, RX2_PIN, TX2_PIN);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  analogReadResolution(12);
  delay(300);
  Serial.println("\n========== SignCare cek perangkat DevKit ==========");
  scanI2C();
  testLeds();
  Serial.println("[cek] mulai pemantauan tiap 2 detik (tutup LDR / gerakkan tangan di depan HC-SR04)");
}

void loop() {
  pollUart();
  static uint32_t last = 0, lastOk = 0;
  static int ldrMin = 4095, ldrMax = 0;
  int ldr = analogRead(LDR_PIN);
  ldrMin = min(ldrMin, ldr);
  ldrMax = max(ldrMax, ldr);

  static float d = -1;
  static uint32_t lastJson = 0, jsonOk = 0;
  if (millis() - lastJson >= 500) {
    float dt = (millis() - lastJson) / 1000.0f;
    lastJson = millis();
    d = readDistanceCm();
    Serial.printf("@{\"up\":%lu,\"uart_total\":%lu,\"uart_rate\":%.1f,\"uart_bad\":%lu,"
                  "\"label\":\"%s\",\"conf\":%.2f,\"dist\":%.1f,\"ldr\":%d,\"ldr_min\":%d,"
                  "\"ldr_max\":%d,\"oled\":%s,\"i2c\":%d,\"led\":%d}\n",
                  (unsigned long)(millis() / 1000), (unsigned long)uartOk,
                  (uartOk - jsonOk) / dt, (unsigned long)uartBad, lastLabel, lastConf, d, ldr,
                  ldrMin, ldrMax, oledOk ? "true" : "false", i2cCount,
                  ledOn < 0 ? -1 : LED_PINS[ledOn]);
    jsonOk = uartOk;
  }

  if (millis() - last >= 2000) {
    last = millis();
    Serial.printf("[cek] UART: %s (valid %lu, sampah %lu, terakhir %s) | HC-SR04: ",
                  uartOk > lastOk ? "OK" : "TIDAK ADA DATA", (unsigned long)uartOk,
                  (unsigned long)uartBad, lastLabel);
    if (d < 0) Serial.print("TIDAK ADA ECHO");
    else Serial.printf("%.1f cm", d);
    Serial.printf(" | LDR: %d (min %d, maks %d)\n", ldr, ldrMin, ldrMax);
    lastOk = uartOk;
    if (oledOk) {
      oled.clearDisplay();
      oled.setTextSize(1);
      oled.setCursor(0, 0);
      oled.println("SignCare cek");
      oled.printf("UART: %s\n", lastLabel);
      if (d < 0) oled.println("Jarak: -");
      else oled.printf("Jarak: %.0f cm\n", d);
      oled.printf("LDR : %d\n", ldr);
      oled.display();
    }
  }
  // LED berkedip bergantian terus (26 -> 27 -> 32), ganti tiap 1 detik
  static uint32_t lastLed = 0;
  static int ledIdx = 0;
  if (millis() - lastLed >= 1000) {
    lastLed = millis();
    for (int i = 0; i < 3; i++) digitalWrite(LED_PINS[i], i == ledIdx ? HIGH : LOW);
    ledOn = ledIdx;
    ledIdx = (ledIdx + 1) % 3;
  }
  delay(5);
}
