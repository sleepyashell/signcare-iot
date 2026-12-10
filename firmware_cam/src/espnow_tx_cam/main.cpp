// SignCare - TES ESP-NOW, sisi PENGIRIM (ESP32-CAM).
//
// Belum ada model Edge Impulse: firmware ini mengirim label PALSU berurutan
// (seolah-olah hasil deteksi ~5 frame/detik) supaya jalur wireless bisa dites dulu.
// Nanti bagian "label palsu" diganti hasil run_classifier().
//
// Cara kerja:
//   1. Cari DevKit: pindah-pindah channel 1..13 sambil mendengarkan beacon "SC1|HELLO".
//      Begitu ketemu -> simpan MAC + channel DevKit. Tidak perlu ketik MAC manual.
//   2. Kirim "#LABEL,CONF" langsung (unicast) ke DevKit, dengan konfirmasi terima (ACK).
//   3. Kalau 15 kiriman berturut-turut gagal -> cari ulang DevKit.
//
// LED merah kecil di belakang ESP32-CAM (GPIO 33) berkedip tiap kiriman sukses.
// Log di Serial Monitor (115200) lewat USB MB shield.

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#define STATUS_LED 33  // LED merah onboard, aktif LOW

static const char *BEACON = "SC1|HELLO";
static const uint32_t FRAME_MS = 200;  // ~5 "frame" per detik

static volatile bool found = false;
static uint8_t devkitMac[6];
static uint8_t devkitChannel = 0;
static uint8_t currentChannel = 1;

static volatile uint32_t sentOk = 0, sentFail = 0;
static volatile uint32_t failStreak = 0;

static void onRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (found) return;
  if (len == (int)strlen(BEACON) && memcmp(data, BEACON, len) == 0) {
    memcpy(devkitMac, info->src_addr, 6);
    devkitChannel = currentChannel;
    found = true;
  }
}

#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
static void onSent(const wifi_tx_info_t *, esp_now_send_status_t st) {
#else
static void onSent(const uint8_t *, esp_now_send_status_t st) {
#endif
  if (st == ESP_NOW_SEND_SUCCESS) {
    sentOk++;
    failStreak = 0;
    digitalWrite(STATUS_LED, !digitalRead(STATUS_LED));
  } else {
    sentFail++;
    failStreak++;
  }
}

static void setChannel(uint8_t ch) {
  currentChannel = ch;
  esp_wifi_set_channel(ch, WIFI_SECOND_CHAN_NONE);
}

// Pindah-pindah channel sampai beacon DevKit terdengar.
static void findDevkit() {
  if (devkitChannel && esp_now_is_peer_exist(devkitMac)) esp_now_del_peer(devkitMac);
  found = false;
  Serial.println("[tx] mencari DevKit (beacon SC1|HELLO)...");
  while (!found) {
    for (uint8_t ch = 1; ch <= 13 && !found; ch++) {
      setChannel(ch);
      uint32_t t0 = millis();
      while (!found && millis() - t0 < 700) delay(10);  // beacon tiap 500 ms
    }
    if (!found) Serial.println("[tx] belum ketemu, ulangi scan. DevKit sudah nyala?");
  }
  setChannel(devkitChannel);

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, devkitMac, 6);
  peer.channel = devkitChannel;
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = false;
  esp_now_add_peer(&peer);
  failStreak = 0;

  Serial.printf("[tx] DevKit KETEMU: %02X:%02X:%02X:%02X:%02X:%02X di channel %u\n",
                devkitMac[0], devkitMac[1], devkitMac[2], devkitMac[3], devkitMac[4],
                devkitMac[5], devkitChannel);
}

// Urutan label palsu: {label, jumlah frame}. Mirip pasien: netral, lalu berisyarat.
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
  delay(300);
  Serial.println("\n[tx] SignCare tes ESP-NOW - PENGIRIM (ESP32-CAM, label palsu)");

  pinMode(STATUS_LED, OUTPUT);
  digitalWrite(STATUS_LED, HIGH);  // mati

  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  if (esp_now_init() != ESP_OK) {
    Serial.println("[tx] esp_now_init GAGAL");
    while (true) delay(1000);
  }
  esp_now_register_recv_cb(onRecv);
  esp_now_register_send_cb(onSent);

  Serial.printf("[tx] MAC ESP32-CAM: %s\n", WiFi.macAddress().c_str());
  findDevkit();
}

void loop() {
  static int step = 0, frame = 0;
  static uint32_t lastStat = 0;

  if (failStreak >= 15) {
    Serial.println("[tx] 15 kiriman gagal berturut-turut, DevKit hilang?");
    findDevkit();
  }

  const Step &s = SCRIPT[step];
  float conf = s.baseConf + (random(-30, 31) / 1000.0f);  // variasi +-0.03
  conf = constrain(conf, 0.0f, 0.99f);
  char msg[40];
  int n = snprintf(msg, sizeof(msg), "#%s,%.2f", s.label, conf);
  esp_now_send(devkitMac, (const uint8_t *)msg, n);
  Serial.printf("[tx] %s\n", msg);

  if (++frame >= s.frames) {
    frame = 0;
    step = (step + 1) % SCRIPT_LEN;
  }

  if (millis() - lastStat >= 5000) {
    lastStat = millis();
    Serial.printf("[tx] --- sukses %lu, gagal %lu\n", (unsigned long)sentOk,
                  (unsigned long)sentFail);
  }
  delay(FRAME_MS);
}
