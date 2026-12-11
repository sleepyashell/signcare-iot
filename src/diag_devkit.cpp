#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <esp_now.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

// Pemetaan Pin sesuai PRD.md (ESP32 DevKit - Node Kasur)
#define CAM_RX_PIN        16   // UART2 RX2 <- U0T ESP32-CAM (opsional jika pakai kabel)
#define CAM_TX_PIN        17   // UART2 TX2
#define HCSR_TRIG_PIN     18
#define HCSR_ECHO_PIN     19   // Wajib via pembagi tegangan 1k & 2k (5V -> 3.3V)
#define I2C_SDA_PIN       21
#define I2C_SCL_PIN       22
#define LED_IND_1_PIN     26   // LED Indikator 1
#define LED_IND_2_PIN     27   // LED Indikator 2
#define LED_WARM_PIN      32   // LED Redup Hangat (area tangan)
#define LDR_AO_PIN        34   // ADC1

#define OLED_WIDTH        128
#define OLED_HEIGHT       64
#define OLED_ADDR         0x3C
#define LDR_DARK_THRESH   2000

typedef struct __attribute__((packed)) {
  char label[16];
  float confidence;
  bool camOk;
  uint32_t frameCount;
} CamPacket;

Adafruit_SSD1306 display(OLED_WIDTH, OLED_HEIGHT, &Wire, -1);

bool oledFound = false;
bool espNowReady = false;
String lastCamPacket = "-";
String lastCamSource = "-";
unsigned long lastCamSeenMs = 0;
unsigned long lastReportMs = 0;
uint8_t ledStep = 0;

volatile bool espNowHasNewPacket = false;
CamPacket espNowIncoming = {};

void onEspNowRecv(const uint8_t *mac_addr, const uint8_t *data, int len) {
  if (len == sizeof(CamPacket)) {
    memcpy((void *)&espNowIncoming, data, sizeof(CamPacket));
    espNowHasNewPacket = true;
  }
}

bool initEspNow() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();

  if (esp_now_init() != ESP_OK) {
    Serial.println("[ESP-NOW] GAGAL inisialisasi!");
    return false;
  }

  esp_now_register_recv_cb(onEspNowRecv);
  Serial.print("[ESP-NOW] SIAP MENERIMA | MAC DevKit: ");
  Serial.println(WiFi.macAddress());
  return true;
}

void scanI2C() {
  Serial.println("[I2C] Memindai perangkat I2C (SDA=21, SCL=22)...");
  byte count = 0;
  for (byte addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      Serial.printf("  -> Ditemukan perangkat I2C di alamat 0x%02X", addr);
      if (addr == OLED_ADDR) {
        Serial.print(" (OLED SSD1306)");
        oledFound = true;
      }
      Serial.println();
      count++;
    }
  }
  if (count == 0) {
    Serial.println("[I2C] Tidak ada perangkat I2C terdeteksi!");
  }
}

float readHCSR04Cm() {
  digitalWrite(HCSR_TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(HCSR_TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(HCSR_TRIG_PIN, LOW);

  unsigned long duration = pulseIn(HCSR_ECHO_PIN, HIGH, 30000UL);
  if (duration == 0) {
    return -1.0f;
  }
  return (duration * 0.0343f) / 2.0f;
}

void pollCameraInputs() {
  // 1. Cek paket masuk dari ESP-NOW (nirkabel)
  if (espNowHasNewPacket) {
    CamPacket pkt;
    noInterrupts();
    memcpy(&pkt, (const void *)&espNowIncoming, sizeof(CamPacket));
    espNowHasNewPacket = false;
    interrupts();

    pkt.label[sizeof(pkt.label) - 1] = '\0';
    char buf[48];
    snprintf(buf, sizeof(buf), "%s,%.2f (F#%lu)", pkt.label, pkt.confidence, (unsigned long)pkt.frameCount);
    lastCamPacket = String(buf);
    lastCamSource = "ESP-NOW";
    lastCamSeenMs = millis();
  }

  // 2. Cek juga UART2 (GPIO 16) jika kabel terpasang
  while (Serial2.available()) {
    String line = Serial2.readStringUntil('\n');
    line.trim();
    if (line.startsWith("#")) {
      lastCamPacket = line.substring(1);
      lastCamSource = "UART2";
      lastCamSeenMs = millis();
    }
  }
}

void testAllLedsStartup() {
  const int pins[] = {LED_IND_1_PIN, LED_IND_2_PIN, LED_WARM_PIN};
  const char *names[] = {"LED Indikator 1 (GPIO 26)", "LED Indikator 2 (GPIO 27)", "LED Redup Hangat (GPIO 32)"};
  Serial.println("[LED] Menguji semua LED secara berurutan...");
  for (int i = 0; i < 3; i++) {
    Serial.printf("  -> ON: %s\n", names[i]);
    digitalWrite(pins[i], HIGH);
    delay(250);
    digitalWrite(pins[i], LOW);
  }
}

void updateOLED(float distCm, int ldrRaw, bool isDark, bool camOnline) {
  if (!oledFound) return;

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.println("SignCare Sensor Check");
  display.drawLine(0, 10, 127, 10, SSD1306_WHITE);

  display.setCursor(0, 14);
  if (distCm < 0) {
    display.println("HCSR: TIMEOUT/ERR");
  } else {
    display.printf("HCSR: %.1f cm %s\n", distCm, (distCm >= 20 && distCm <= 70) ? "[GATE]" : "");
  }

  display.setCursor(0, 26);
  display.printf("LDR : %d (%s)\n", ldrRaw, isDark ? "GELAP" : "TERANG");

  display.setCursor(0, 38);
  if (camOnline) {
    display.printf("CAM : %s\n", lastCamPacket.c_str());
  } else {
    display.println("CAM : MENUNGGU ESPNOW");
  }

  display.setCursor(0, 50);
  display.printf("LED : 26/27/32 AKTIF");
  display.display();
}

void setup() {
  Serial.begin(115200);
  Serial2.begin(115200, SERIAL_8N1, CAM_RX_PIN, CAM_TX_PIN);
  delay(500);

  pinMode(HCSR_TRIG_PIN, OUTPUT);
  pinMode(HCSR_ECHO_PIN, INPUT);
  pinMode(LED_IND_1_PIN, OUTPUT);
  pinMode(LED_IND_2_PIN, OUTPUT);
  pinMode(LED_WARM_PIN, OUTPUT);
  pinMode(LDR_AO_PIN, INPUT);

  Serial.println("\n========================================");
  Serial.println("  SignCare - Diagnostik DevKit (ESP-NOW)");
  Serial.println("========================================");
  Serial.printf("[CHIP] Model: %s | Rev: %d\n", ESP.getChipModel(), ESP.getChipRevision());

  espNowReady = initEspNow();

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  scanI2C();

  if (oledFound) {
    if (display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR)) {
      Serial.println("[OLED] Inisialisasi SSD1306 BERHASIL");
      display.clearDisplay();
      display.setTextSize(1);
      display.setTextColor(SSD1306_WHITE);
      display.setCursor(0, 0);
      display.println("SignCare Diagnostik");
      display.println("ESP-NOW siap...");
      display.display();
    } else {
      Serial.println("[OLED] Gagal alokasi SSD1306!");
      oledFound = false;
    }
  }

  testAllLedsStartup();
  Serial.println("----------------------------------------");
}

void loop() {
  pollCameraInputs();

  if (millis() - lastReportMs < 1000) {
    return;
  }
  lastReportMs = millis();

  float distCm = readHCSR04Cm();

  int ldrRaw = analogRead(LDR_AO_PIN);
  float ldrVolt = (ldrRaw / 4095.0f) * 3.3f;
  bool isDark = (ldrRaw >= LDR_DARK_THRESH);

  ledStep = (ledStep + 1) % 2;
  digitalWrite(LED_IND_1_PIN, ledStep == 0 ? HIGH : LOW);
  digitalWrite(LED_IND_2_PIN, ledStep == 1 ? HIGH : LOW);
  digitalWrite(LED_WARM_PIN, isDark ? HIGH : LOW);

  bool camOnline = (lastCamSeenMs > 0) && (millis() - lastCamSeenMs < 5000);

  Serial.println("--- HASIL DETEKSI SENSOR ---");
  Serial.printf("[OLED]   %s (0x%02X)\n", oledFound ? "TERDETEKSI" : "TIDAK TERDETEKSI", OLED_ADDR);

  if (distCm < 0) {
    Serial.println("[HCSR04] TIDAK TERDETEKSI / Timeout (cek TRIG=18, ECHO=19, VCC=5V)");
  } else {
    Serial.printf("[HCSR04] OK | Jarak: %.1f cm %s\n",
                  distCm, (distCm >= 20.0f && distCm <= 70.0f) ? "(Dalam Gate 20-70cm)" : "(Luar Gate)");
  }

  Serial.printf("[LDR]    OK | Raw: %d / 4095 (%.2f V) -> %s\n",
                ldrRaw, ldrVolt, isDark ? "GELAP" : "TERANG");

  Serial.printf("[LED]    IND1(26)=%s | IND2(27)=%s | HANGAT(32)=%s\n",
                ledStep == 0 ? "ON" : "OFF",
                ledStep == 1 ? "ON" : "OFF",
                isDark ? "ON" : "OFF");

  if (camOnline) {
    Serial.printf("[KAMERA] TERDETEKSI via %s | Paket: %s\n", lastCamSource.c_str(), lastCamPacket.c_str());
  } else {
    Serial.printf("[KAMERA] MENUNGGU DATA (%s / UART2)...\n", espNowReady ? "ESP-NOW siap" : "ESP-NOW err");
  }

  updateOLED(distCm, ldrRaw, isDark, camOnline);
}
