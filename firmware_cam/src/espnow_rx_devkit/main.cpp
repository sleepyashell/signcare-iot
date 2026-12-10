// SignCare - TES ESP-NOW, sisi PENERIMA (ESP32 DevKit / node kasur).
//
// Tujuan: membuktikan ESP32-CAM bisa mengirim "#LABEL,CONF" ke DevKit tanpa kabel data.
// Ini firmware tes, bukan firmware node kasur final (itu bagian Adit di src/).
//
// Cara kerja:
//   - DevKit memancarkan "beacon" SC1|HELLO tiap 500 ms supaya ESP32-CAM bisa menemukan
//     MAC address dan channel DevKit sendiri (tidak perlu ketik MAC manual).
//   - Setiap pesan "#LABEL,CONF" dari ESP32-CAM dicetak ke Serial Monitor (115200).
//   - Tiap 5 detik dicetak statistik: jumlah paket/detik dan kekuatan sinyal (RSSI).
//
// WIFI_CHANNEL: channel radio. Nanti kalau DevKit konek ke router untuk MQTT, channel
// otomatis ikut router, dan ESP32-CAM tetap menemukannya lewat beacon.

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

static const uint8_t WIFI_CHANNEL = 1;
static const uint8_t BROADCAST[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
static const char *BEACON = "SC1|HELLO";

static volatile uint32_t rxCount = 0;
static volatile int lastRssi = 0;

// Antrean kecil: callback ESP-NOW jalan di task Wi-Fi, jadi jangan Serial.print di sana.
struct Msg {
  uint8_t mac[6];
  char text[48];
  int rssi;
};
static QueueHandle_t rxQueue;

static void onRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (len <= 0 || data[0] != '#') return;  // hanya pesan berformat #LABEL,CONF
  Msg m;
  memcpy(m.mac, info->src_addr, 6);
  int n = min(len, (int)sizeof(m.text) - 1);
  memcpy(m.text, data, n);
  m.text[n] = 0;
  m.rssi = info->rx_ctrl ? info->rx_ctrl->rssi : 0;
  rxCount++;
  lastRssi = m.rssi;
  xQueueSend(rxQueue, &m, 0);
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[rx] SignCare tes ESP-NOW - PENERIMA (DevKit)");

  rxQueue = xQueueCreate(16, sizeof(Msg));

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  esp_wifi_set_channel(WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);

  if (esp_now_init() != ESP_OK) {
    Serial.println("[rx] esp_now_init GAGAL");
    while (true) delay(1000);
  }
  esp_now_register_recv_cb(onRecv);

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, BROADCAST, 6);
  peer.channel = 0;  // 0 = channel yang sedang dipakai
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = false;
  esp_now_add_peer(&peer);

  Serial.printf("[rx] MAC DevKit : %s\n", WiFi.macAddress().c_str());
  Serial.printf("[rx] channel    : %u\n", WIFI_CHANNEL);
  Serial.println("[rx] menunggu data dari ESP32-CAM...");
}

void loop() {
  static uint32_t lastBeacon = 0, lastStat = 0, lastCount = 0;
  uint32_t now = millis();

  if (now - lastBeacon >= 500) {
    lastBeacon = now;
    esp_now_send(BROADCAST, (const uint8_t *)BEACON, strlen(BEACON));
  }

  Msg m;
  while (xQueueReceive(rxQueue, &m, 0) == pdTRUE) {
    Serial.printf("[rx] %02X:%02X:%02X:%02X:%02X:%02X  %-24s rssi %d\n", m.mac[0], m.mac[1],
                  m.mac[2], m.mac[3], m.mac[4], m.mac[5], m.text, m.rssi);
  }

  if (now - lastStat >= 5000) {
    uint32_t c = rxCount;
    float rate = (c - lastCount) / ((now - lastStat) / 1000.0f);
    if (lastStat) {
      Serial.printf("[rx] --- %.1f paket/detik, total %lu, sinyal %d dBm %s\n", rate,
                    (unsigned long)c, lastRssi,
                    c == lastCount ? "(BELUM ADA DATA)" : "");
    }
    lastCount = c;
    lastStat = now;
  }
  delay(5);
}
