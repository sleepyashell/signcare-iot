#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include "esp_camera.h"
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"

// Pinout AI-Thinker ESP32-CAM (OV2640)
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27

#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

#define FLASH_LED_PIN      4
#define STATUS_LED_PIN    33  // Active LOW di AI-Thinker ESP32-CAM

typedef struct __attribute__((packed)) {
  char label[16];
  float confidence;
  bool camOk;
  uint32_t frameCount;
} CamPacket;

uint8_t broadcastAddress[] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
bool espNowReady = false;
bool cameraReady = false;
unsigned long lastCheckMs = 0;
uint32_t frameCounter = 0;

void onEspNowSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
  Serial.printf("[ESP-NOW] Status kirim: %s\n",
                status == ESP_NOW_SEND_SUCCESS ? "OK" : "GAGAL");
}

bool initEspNow() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();

  if (esp_now_init() != ESP_OK) {
    Serial.println("[ESP-NOW] GAGAL inisialisasi!");
    return false;
  }

  esp_now_register_send_cb(onEspNowSent);

  esp_now_peer_info_t peerInfo = {};
  memcpy(peerInfo.peer_addr, broadcastAddress, 6);
  peerInfo.channel = 0;
  peerInfo.encrypt = false;

  if (esp_now_add_peer(&peerInfo) != ESP_OK) {
    Serial.println("[ESP-NOW] GAGAL tambah broadcast peer!");
    return false;
  }

  Serial.print("[ESP-NOW] SIAP | MAC ESP32-CAM: ");
  Serial.println(WiFi.macAddress());
  return true;
}

void sendCamPacket(const char *label, float conf, bool camOk) {
  // Tetap kirim via UART (#...) jika sewaktu-waktu kabel UART dipasang
  Serial.printf("#%s,%.2f\n", label, conf);

  if (!espNowReady) return;

  CamPacket pkt = {};
  strncpy(pkt.label, label, sizeof(pkt.label) - 1);
  pkt.confidence = conf;
  pkt.camOk = camOk;
  pkt.frameCount = frameCounter;

  esp_err_t res = esp_now_send(broadcastAddress, (uint8_t *)&pkt, sizeof(pkt));
  if (res != ESP_OK) {
    Serial.printf("[ESP-NOW] Error send: 0x%x\n", res);
  }
}

bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_QVGA;
  config.jpeg_quality = 12;
  config.fb_count = psramFound() ? 2 : 1;
  config.grab_mode = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[KAMERA] GAGAL init (err=0x%x)\n", err);
    return false;
  }

  sensor_t *s = esp_camera_sensor_get();
  if (s != nullptr) {
    Serial.printf("[KAMERA] TERDETEKSI - PID: 0x%04X\n", s->id.PID);
  } else {
    Serial.println("[KAMERA] TERDETEKSI (sensor_t OK)");
  }
  return true;
}

void testOnboardLeds() {
  Serial.println("[LED] Menguji Flash LED (GPIO 4) & Status LED (GPIO 33)...");
  digitalWrite(FLASH_LED_PIN, HIGH);
  digitalWrite(STATUS_LED_PIN, LOW);  // ON (active low)
  delay(150);
  digitalWrite(FLASH_LED_PIN, LOW);
  digitalWrite(STATUS_LED_PIN, HIGH); // OFF
}

void setup() {
  WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0); // Cegah brownout saat kamera/WiFi aktif
  Serial.begin(115200);
  delay(500);

  pinMode(FLASH_LED_PIN, OUTPUT);
  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(FLASH_LED_PIN, LOW);
  digitalWrite(STATUS_LED_PIN, HIGH);

  Serial.println("\n========================================");
  Serial.println("  SignCare - Diagnostik ESP32-CAM (ESP-NOW)");
  Serial.println("========================================");
  Serial.printf("[CHIP]   Model: %s | Rev: %d\n", ESP.getChipModel(), ESP.getChipRevision());
  Serial.printf("[PSRAM]  %s (%u bytes)\n", psramFound() ? "TERDETEKSI" : "TIDAK ADA", ESP.getPsramSize());

  testOnboardLeds();
  espNowReady = initEspNow();
  cameraReady = initCamera();
  Serial.println("----------------------------------------");
}

void loop() {
  if (millis() - lastCheckMs < 2000) {
    return;
  }
  lastCheckMs = millis();

  if (!cameraReady) {
    Serial.println("[KAMERA] Tidak aktif, mencoba init ulang...");
    cameraReady = initCamera();
    if (!cameraReady) {
      sendCamPacket("CAM_ERR", 0.00f, false);
      return;
    }
  }

  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    Serial.println("[KAMERA] Gagal ambil frame!");
    sendCamPacket("CAM_ERR", 0.00f, false);
    return;
  }

  frameCounter++;
  Serial.printf("[KAMERA] Frame #%lu OK | %dx%d | %u bytes\n",
                (unsigned long)frameCounter, fb->width, fb->height, (unsigned int)fb->len);
  esp_camera_fb_return(fb);

  // Kedip status LED singkat sebagai tanda hidup
  digitalWrite(STATUS_LED_PIN, LOW);
  delay(50);
  digitalWrite(STATUS_LED_PIN, HIGH);

  sendCamPacket("Netral", 0.99f, true);
}
