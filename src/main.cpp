// SignCare - firmware node kasur (ESP32 DevKit), sesuai PRD.md bagian 3.2, 4.2, dan 5.
//
// Alur:  ESP32-CAM --UART "#LABEL,CONF"--> DevKit --MQTT--> Dashboard nurse station
//                                          DevKit <--MQTT "Menuju"-- Dashboard
//
// Pin (PRD 4.2):
//   ESP32-CAM U0T -> GPIO 16 (RX2)      HC-SR04 TRIG 18, ECHO 19 (lewat pembagi tegangan 1k/2k)
//   LDR AO        -> GPIO 34            OLED SDA 21, SCL 22 (0x3C)
//   LED indikator -> GPIO 26 (proses), GPIO 27 (terkirim / perawat menuju)
//   LED redup hangat (area tangan) -> GPIO 32
//
// Wi-Fi dan nomor kasur TIDAK ditulis di kode. Atur sekali lewat Serial Monitor (115200), atau
// lewat kotak perintah di firmware_cam/tools/hw_monitor.py:
//   wifi              -> lalu ketik SSID, lalu password (disimpan di memori DevKit)
//   kasur Kasur-3     -> ganti nomor kasur (dipakai di topik MQTT)
//   info              -> tampilkan status
//   lupa              -> hapus Wi-Fi tersimpan
//   wifi kamera       -> pakai hotspot ESP32-CAM (SignCare-CAM) + broker lokal di laptop
//   broker lokal      -> broker MQTT di laptop (dashboard/local_broker.py), dicari lewat mDNS
//   broker <host>     -> broker MQTT lain, misal: broker broker.hivemq.com

#include <Arduino.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include <PubSubClient.h>
#include <Preferences.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <sys/time.h>

// ---------------- Konfigurasi ----------------
#define ENABLE_HCSR04_GATE true  // false untuk uji A/B tanpa HC-SR04 (PRD 3.2 butir 3)
#define GATE_MIN_CM 20.0f
#define GATE_MAX_CM 70.0f

#define TOLONG_FRAMES 6        // Tolong: >= 6 frame berturut-turut
#define TOLONG_CONF 0.90f      //         dengan confidence > 0.90
#define TOLONG_BYPASS 0.92f    //         confidence > 0.92 boleh di luar gate HC-SR04
#define NORMAL_FRAMES 3        // Toilet/Sakit: >= 3 frame berturut-turut
#define NORMAL_CONF 0.50f      //         confidence minimal (sama dengan ambang di ESP32-CAM)
#define HOLD_MS 2000           // Hold-to-Confirm 2 detik

// LDR modul 4-pin: nilai AO naik saat gelap. Kalau di modulmu terbalik, ubah ke 0.
#define LDR_GELAP_JIKA_TINGGI 1
#define LDR_AMBANG_GELAP 2600   // masuk mode gelap
#define LDR_AMBANG_TERANG 2300  // keluar mode gelap (histeresis supaya LED tidak berkedip)

#define MQTT_BROKER "broker.hivemq.com"  // bawaan, sama dengan dashboard/.env.example
#define LOCAL_BROKER_MDNS "signcare-broker"  // nama yang diumumkan dashboard/local_broker.py
#define CAM_AP_SSID "SignCare-CAM"         // hotspot bawaan firmware inference_cam
#define CAM_AP_PASS "signcare123"
#define MQTT_PORT 1883
#define TOPIC_PREFIX "signcare/bed"
#define STATUS_EVERY_MS 5000
#define SENT_SCREEN_MS 60000   // layar "menunggu perawat" setelah panggilan terkirim
#define ACK_SCREEN_MS 20000    // layar "Perawat sedang menuju"
#define CAM_TIMEOUT_MS 5000    // tidak ada label dari ESP32-CAM selama ini = kamera terputus

// ---------------- Pin ----------------
#define RX2_PIN 16
#define TX2_PIN 17
#define TRIG_PIN 18
#define ECHO_PIN 19
#define LDR_PIN 34
#define SDA_PIN 21
#define SCL_PIN 22
#define LED_PROSES 26
#define LED_KIRIM 27
#define LED_HANGAT 32

// ---------------- Label ----------------
enum Label { NETRAL = 0, TOLONG, TOILET, SAKIT, NLABEL };
static const char *LABEL_NAME[NLABEL] = {"Netral", "Tolong", "Toilet", "Sakit"};
static const char *LABEL_UPPER[NLABEL] = {"NETRAL", "TOLONG", "TOILET", "SAKIT"};
static const char *PRIORITY[NLABEL] = {"-", "Tinggi", "Biasa", "Sedang"};

enum State { IDLE, HOLD, SENT, ACK };

static Adafruit_SSD1306 oled(128, 64, &Wire, -1);
static bool oledOk = false;
static WiFiClient net;
static PubSubClient mqtt(net);
static Preferences prefs;

static String wifiSsid, wifiPass, bedId = "Kasur-1", brokerHost = MQTT_BROKER;
static String topicCall, topicStatus, topicAck;
static bool everConnected = false;

// data sensor
static float distCm = -1;
static float ldrSmooth = 0;
static int ldrMin = 4095, ldrMax = 0;
static bool dark = false;

// data kamera
static uint32_t uartOk = 0, uartBad = 0;
static int lastLabel = -1;
static float lastConf = 0;
static uint32_t lastFrameMs = 0;
static bool camError = false;

// state machine
static State state = IDLE;
static int tolongStreak = 0;
static int streakLabel = -1, streak = 0;
static int holdLabel = -1;
static float holdConf = 0;
static uint32_t holdStart = 0, stateMs = 0;
static int sentLabel = -1;
static bool needNetral = false;  // setelah terkirim, pasien harus menurunkan tangan dulu
static uint32_t hintUntil = 0;
static String hintText;

// ---------------- Util ----------------
static bool online() { return WiFi.status() == WL_CONNECTED && mqtt.connected(); }

static bool inGate() { return distCm >= GATE_MIN_CM && distCm <= GATE_MAX_CM; }

static bool gateOk() { return !ENABLE_HCSR04_GATE || inGate(); }

static int parseLabel(const char *s) {
  for (int i = 0; i < NLABEL; i++)
    if (!strcasecmp(s, LABEL_NAME[i])) return i;
  return -1;
}

static void setState(State s) {
  state = s;
  stateMs = millis();
}

static void hint(const String &t) {
  hintText = t;
  hintUntil = millis() + 2500;
}

static void jsonNum(char *out, size_t n, float v, int dec) {
  if (v < 0) snprintf(out, n, "null");
  else snprintf(out, n, "%.*f", dec, v);
}

static void appendTimestamp(String &s) {
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  if (tv.tv_sec > 1700000000) {  // jam sudah tersinkron NTP
    char b[40];
    snprintf(b, sizeof(b), ",\"timestamp_ms\":%llu",
             (unsigned long long)tv.tv_sec * 1000ULL + tv.tv_usec / 1000);
    s += b;
  }
}

// ---------------- MQTT ----------------
static void buildTopics() {
  String base = String(TOPIC_PREFIX) + "/" + bedId;
  topicCall = base + "/call";
  topicStatus = base + "/status";
  topicAck = base + "/ack";
}

static void publishStatus() {
  if (!online()) return;
  char d[16];
  jsonNum(d, sizeof(d), distCm, 1);
  String s = "{\"bed_id\":\"" + bedId + "\",\"online\":true,\"distance_cm\":" + d +
             ",\"ldr_raw\":" + String((int)ldrSmooth) + ",\"led_assist\":" +
             (dark ? "true" : "false") + "}";
  mqtt.publish(topicStatus.c_str(), s.c_str(), true);
}

static bool sendCall(int label, float conf) {
  if (!online()) {
    Serial.printf("[call] %s TIDAK terkirim: koneksi terputus\n", LABEL_NAME[label]);
    hint("Gagal kirim");
    return false;
  }
  char d[16];
  jsonNum(d, sizeof(d), distCm, 1);
  String s = "{\"bed_id\":\"" + bedId + "\",\"label\":\"" + LABEL_NAME[label] +
             "\",\"priority\":\"" + PRIORITY[label] + "\",\"confidence\":" + String(conf, 2) +
             ",\"distance_cm\":" + d + ",\"ldr_raw\":" + String((int)ldrSmooth) +
             ",\"led_assist\":" + (dark ? "true" : "false");
  appendTimestamp(s);
  s += "}";
  bool ok = mqtt.publish(topicCall.c_str(), s.c_str());
  Serial.printf("[call] %s %s: %s\n", ok ? "terkirim" : "GAGAL", topicCall.c_str(), s.c_str());
  if (ok) {
    sentLabel = label;
    needNetral = true;
    setState(SENT);
  }
  return ok;
}

static void onMqtt(char *topic, byte *payload, unsigned int len) {
  String body;
  for (unsigned int i = 0; i < len; i++) body += (char)payload[i];
  Serial.printf("[ack] %s: %s\n", topic, body.c_str());
  if (topicAck == topic && body.indexOf("Menuju") >= 0) setState(ACK);
}

static void maintainNetwork() {
  static uint32_t lastTry = 0;
  static bool wifiStarted = false;
  if (wifiSsid.isEmpty()) return;
  if (!wifiStarted) {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
    wifiStarted = true;
    Serial.printf("[wifi] menyambung ke '%s'...\n", wifiSsid.c_str());
  }
  if (WiFi.status() != WL_CONNECTED || mqtt.connected()) return;
  if (millis() - lastTry < 5000) return;
  lastTry = millis();

  static bool ntpStarted = false;
  if (!ntpStarted) {
    configTime(7 * 3600, 0, "pool.ntp.org", "time.google.com");
    ntpStarted = true;
    Serial.printf("[wifi] tersambung, IP %s\n", WiFi.localIP().toString().c_str());
  }
  String id = "signcare-" + WiFi.macAddress();
  id.replace(":", "");
  if (brokerHost == "lokal") {  // cari laptop lewat mDNS, IP-nya bisa berubah
    static bool mdnsStarted = false;
    if (!mdnsStarted) mdnsStarted = MDNS.begin("signcare-kasur");
    IPAddress ip = MDNS.queryHost(LOCAL_BROKER_MDNS, 2000);
    if (ip == IPAddress(0, 0, 0, 0)) {
      Serial.println("[mqtt] broker lokal tidak ditemukan (jalankan dashboard/local_broker.py "
                     "dan izinkan di Windows Firewall), coba lagi 5 detik");
      return;
    }
    mqtt.setServer(ip, MQTT_PORT);
    Serial.printf("[mqtt] broker lokal di %s\n", ip.toString().c_str());
  } else {
    mqtt.setServer(brokerHost.c_str(), MQTT_PORT);
  }
  String will = "{\"bed_id\":\"" + bedId + "\",\"online\":false}";
  Serial.printf("[mqtt] menyambung ke %s...\n", brokerHost.c_str());
  if (mqtt.connect(id.c_str(), topicStatus.c_str(), 1, true, will.c_str())) {
    mqtt.subscribe(topicAck.c_str(), 1);
    everConnected = true;
    Serial.printf("[mqtt] tersambung, kirim ke %s, dengar %s\n", topicCall.c_str(),
                  topicAck.c_str());
    publishStatus();
  } else {
    Serial.printf("[mqtt] gagal (rc=%d), coba lagi 5 detik\n", mqtt.state());
  }
}

// ---------------- Logika deteksi (PRD 3.2 butir 3-4) ----------------
static void cancelHold(const char *why) {
  Serial.printf("[hold] %s dibatalkan: %s\n", LABEL_NAME[holdLabel], why);
  hint(why);
  holdLabel = -1;
  setState(IDLE);
}

static void onFrame(int label, float conf) {
  lastFrameMs = millis();
  lastLabel = label;
  lastConf = conf;
  camError = false;

  if (label == NETRAL) needNetral = false;
  bool gate = gateOk();

  // Jalur Tolong: tanpa Hold-to-Confirm, >= 6 frame conf > 0.90, bypass gate jika conf > 0.92
  if (label == TOLONG && conf > TOLONG_CONF && (gate || conf > TOLONG_BYPASS)) tolongStreak++;
  else tolongStreak = 0;
  if (label == TOLONG && conf > TOLONG_CONF && !gate && conf <= TOLONG_BYPASS)
    hint("Jarak 20-70 cm");
  if (tolongStreak >= TOLONG_FRAMES && !needNetral) {
    tolongStreak = 0;
    if (state == HOLD) holdLabel = -1;
    sendCall(TOLONG, conf);
    return;
  }

  // Jalur non-darurat (Toilet, Sakit)
  bool normal = (label == TOILET || label == SAKIT) && conf >= NORMAL_CONF;
  if (state == HOLD) {
    if (label != holdLabel) cancelHold(label == NETRAL ? "Tangan turun" : "Pose berubah");
    else if (!gate) cancelHold("Jarak 20-70 cm");
    else holdConf = max(holdConf, conf);
  }
  if (normal && gate) {
    if (label == streakLabel) streak++;
    else streakLabel = label, streak = 1;
  } else {
    if (normal && !gate) hint("Jarak 20-70 cm");
    streakLabel = -1;
    streak = 0;
  }
  if (state != HOLD && streak >= NORMAL_FRAMES && !needNetral) {
    holdLabel = streakLabel;
    holdConf = conf;
    holdStart = millis();
    setState(HOLD);
    Serial.printf("[hold] %s: tahan pose 2 detik\n", LABEL_NAME[holdLabel]);
  }
}

static void updateStateTimers() {
  uint32_t now = millis();
  if (state == HOLD) {
    if (now - lastFrameMs > 2500) cancelHold("Kamera berhenti");
    else if (now - holdStart >= HOLD_MS) {
      int l = holdLabel;
      holdLabel = -1;
      streak = 0;
      if (!sendCall(l, holdConf)) setState(IDLE);
    }
  } else if (state == SENT && now - stateMs > SENT_SCREEN_MS) {
    setState(IDLE);
  } else if (state == ACK && now - stateMs > ACK_SCREEN_MS) {
    setState(IDLE);
  }
}

// ---------------- UART dari ESP32-CAM (PRD 5.1) ----------------
static void pollUart() {
  static char buf[128];
  static size_t len = 0;
  while (Serial2.available()) {
    char c = Serial2.read();
    if (c == '\r') continue;
    if (c != '\n') {
      if (len < sizeof(buf) - 1) buf[len++] = c;
      else len = 0;
      continue;
    }
    buf[len] = 0;
    len = 0;
    if (buf[0] != '#') {  // log boot / [ei] diabaikan, alamat pratinjau diteruskan
      if (!strncmp(buf, "[wifi]", 6) || !strncmp(buf, "[cam]", 5))
        Serial.printf("[esp32cam] %s\n", buf);
      continue;
    }
    char *comma = strchr(buf, ',');
    if (!comma) { uartBad++; continue; }
    *comma = 0;
    if (!strcmp(buf + 1, "CAM_ERR")) { camError = true; lastFrameMs = millis(); continue; }
    int label = parseLabel(buf + 1);
    float conf = atof(comma + 1);
    if (label < 0 || conf < 0 || conf > 1) { uartBad++; continue; }
    uartOk++;
    onFrame(label, conf);
  }
}

// ---------------- Sensor ----------------
static float readDistanceCm() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(3);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  unsigned long us = pulseIn(ECHO_PIN, HIGH, 30000);
  return us ? us / 58.0f : -1.0f;
}

static void readSensors() {
  static uint32_t last = 0;
  static float hist[3] = {-1, -1, -1};
  static int hi = 0;
  if (millis() - last < 150) return;
  last = millis();

  hist[hi] = readDistanceCm();  // median 3 bacaan supaya satu pantulan salah tidak lolos
  hi = (hi + 1) % 3;
  float a = hist[0], b = hist[1], c = hist[2];
  distCm = max(min(a, b), min(max(a, b), c));

  int raw = analogRead(LDR_PIN);
  ldrSmooth = ldrSmooth == 0 ? raw : ldrSmooth * 0.8f + raw * 0.2f;
  ldrMin = min(ldrMin, raw);
  ldrMax = max(ldrMax, raw);
  int v = LDR_GELAP_JIKA_TINGGI ? (int)ldrSmooth : 4095 - (int)ldrSmooth;
  if (!dark && v > LDR_AMBANG_GELAP) dark = true;
  else if (dark && v < LDR_AMBANG_TERANG) dark = false;
}

// ---------------- Keluaran: LED & OLED ----------------
static void updateLeds() {
  uint32_t t = millis();
  bool proses = state == HOLD || tolongStreak > 0;
  bool putus = !online() && (everConnected || t > 20000);
  digitalWrite(LED_PROSES, proses ? (t / 125) % 2 : putus ? (t / 500) % 2 : LOW);
  digitalWrite(LED_KIRIM, state == SENT ? HIGH : state == ACK ? (t / 250) % 2 : LOW);
  digitalWrite(LED_HANGAT, dark ? HIGH : LOW);  // PRD 3.2 butir 2
}

static void centered(const char *s, int y, int size) {
  oled.setTextSize(size);
  int w = strlen(s) * 6 * size;
  oled.setCursor(max(0, (128 - w) / 2), y);
  oled.print(s);
}

static void drawOled() {
  static uint32_t last = 0;
  if (!oledOk || millis() - last < 150) return;
  last = millis();
  uint32_t now = millis();
  oled.clearDisplay();
  oled.setTextColor(SSD1306_WHITE);

  bool putus = !online();
  if (putus && !everConnected && now < 20000 && !wifiSsid.isEmpty()) {
    centered("SignCare", 8, 2);
    centered("Menyambungkan...", 36, 1);
    centered(bedId.c_str(), 50, 1);
  } else if (putus) {  // PRD 3.2 butir 1: wajib langsung tampil
    oled.fillRect(0, 0, 128, 64, (now / 600) % 2 ? SSD1306_WHITE : SSD1306_BLACK);
    oled.setTextColor((now / 600) % 2 ? SSD1306_BLACK : SSD1306_WHITE);
    centered("KONEKSI", 4, 2);
    centered("TERPUTUS", 22, 2);
    centered("TEKAN BEL RS", 46, 1);
    if (wifiSsid.isEmpty()) centered("(Wi-Fi belum diatur)", 56, 1);
  } else if (state == ACK) {
    centered("Perawat", 6, 2);
    centered("sedang", 24, 2);
    centered("menuju", 42, 2);
  } else if (state == HOLD) {
    char t[24];
    snprintf(t, sizeof(t), "%s", LABEL_UPPER[holdLabel]);
    centered(t, 2, 2);
    centered("Tahan pose 2 dtk", 24, 1);
    float p = min(1.0f, (now - holdStart) / (float)HOLD_MS);
    oled.drawRect(4, 38, 120, 12, SSD1306_WHITE);
    oled.fillRect(6, 40, (int)(116 * p), 8, SSD1306_WHITE);
    centered("Turunkan tangan = batal", 55, 1);
  } else if (state == SENT) {
    centered(LABEL_UPPER[sentLabel], 2, 2);
    centered("Panggilan terkirim", 24, 1);
    centered("Menunggu perawat...", 38, 1);
  } else {
    oled.setTextSize(1);
    oled.setCursor(0, 0);
    oled.print(bedId);
    oled.setCursor(98, 0);
    oled.print("ONL");
    oled.drawLine(0, 10, 127, 10, SSD1306_WHITE);
    if (tolongStreak > 0) {
      centered("TOLONG", 16, 2);
      char t[24];
      snprintf(t, sizeof(t), "Deteksi %d/%d", tolongStreak, TOLONG_FRAMES);
      centered(t, 36, 1);
    } else if (now < hintUntil) {
      centered(hintText.c_str(), 22, 1);
    } else if (camError || now - lastFrameMs > CAM_TIMEOUT_MS) {
      centered("Kamera tidak", 18, 1);
      centered("terhubung", 30, 1);
    } else {
      centered("Siap", 18, 2);
    }
    oled.setCursor(0, 54);
    if (distCm < 0) oled.print("Jarak -");
    else oled.printf("Jarak %.0fcm", distCm);
    oled.setCursor(80, 54);
    oled.print(dark ? "Gelap" : "Terang");
  }
  oled.display();
}

// ---------------- Perintah Serial ----------------
static void loadPrefs() {
  prefs.begin("signcare", true);
  wifiSsid = prefs.getString("ssid", "");
  wifiPass = prefs.getString("pass", "");
  bedId = prefs.getString("bed", "Kasur-1");
  brokerHost = prefs.getString("broker", MQTT_BROKER);
  prefs.end();
  buildTopics();
}

static void handleSerial() {
  static String line;
  static int ask = 0;  // 1 = menunggu SSID, 2 = menunggu password
  static String newSsid;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c != '\n') {
      if (line.length() < 96) line += c;
      continue;
    }
    String cmd = line;
    line = "";
    cmd.trim();
    if (ask == 1) {
      newSsid = cmd;
      ask = 2;
      Serial.println("[atur] ketik password Wi-Fi lalu Enter (kosongkan jika tanpa password):");
    } else if (ask == 2) {
      ask = 0;
      prefs.begin("signcare", false);
      prefs.putString("ssid", newSsid);
      prefs.putString("pass", cmd);
      prefs.end();
      Serial.printf("[atur] Wi-Fi '%s' disimpan, restart...\n", newSsid.c_str());
      delay(300);
      ESP.restart();
    } else if (cmd == "wifi kamera") {
      prefs.begin("signcare", false);
      prefs.putString("ssid", CAM_AP_SSID);
      prefs.putString("pass", CAM_AP_PASS);
      prefs.putString("broker", "lokal");
      prefs.end();
      Serial.println("[atur] Wi-Fi = hotspot ESP32-CAM, broker = lokal (laptop), restart...");
      delay(300);
      ESP.restart();
    } else if (cmd.startsWith("broker ")) {
      String b = cmd.substring(7);
      b.trim();
      if (b.isEmpty() || b.indexOf(' ') >= 0) {
        Serial.println("[atur] broker tidak valid");
        continue;
      }
      prefs.begin("signcare", false);
      prefs.putString("broker", b);
      prefs.end();
      Serial.printf("[atur] broker = %s, restart...\n", b.c_str());
      delay(300);
      ESP.restart();
    } else if (cmd == "wifi") {
      ask = 1;
      Serial.println("[atur] ketik nama Wi-Fi (SSID) lalu Enter:");
    } else if (cmd.startsWith("kasur ")) {
      String b = cmd.substring(6);
      b.trim();
      if (b.isEmpty() || b.indexOf('/') >= 0 || b.indexOf('+') >= 0 || b.indexOf('#') >= 0) {
        Serial.println("[atur] nomor kasur tidak valid");
        continue;
      }
      prefs.begin("signcare", false);
      prefs.putString("bed", b);
      prefs.end();
      Serial.printf("[atur] kasur = %s, restart...\n", b.c_str());
      delay(300);
      ESP.restart();
    } else if (cmd == "lupa") {
      prefs.begin("signcare", false);
      prefs.remove("ssid");
      prefs.remove("pass");
      prefs.end();
      Serial.println("[atur] Wi-Fi dihapus, restart...");
      delay(300);
      ESP.restart();
    } else if (cmd == "info") {
      Serial.printf("[info] kasur %s | wifi '%s' %s | mqtt %s (%s) | gate HC-SR04 %s | topik %s\n",
                    bedId.c_str(), wifiSsid.c_str(),
                    WiFi.status() == WL_CONNECTED ? "tersambung" : "putus",
                    mqtt.connected() ? "tersambung" : "putus", brokerHost.c_str(),
                    ENABLE_HCSR04_GATE ? "aktif" : "mati", topicCall.c_str());
    } else if (cmd.length()) {
      Serial.println("[atur] perintah: wifi | wifi kamera | broker lokal | broker <host> | "
                     "kasur <nama> | info | lupa");
    }
  }
}

// ---------------- Laporan untuk hw_monitor.py ----------------
static void reportJson() {
  static uint32_t last = 0;
  if (millis() - last < 500) return;
  last = millis();
  static const char *STATE_NAME[] = {"idle", "hold", "terkirim", "menuju"};
  Serial.printf("@{\"up\":%lu,\"uart_total\":%lu,\"uart_rate\":0,\"uart_bad\":%lu,"
                "\"label\":\"%s\",\"conf\":%.2f,\"dist\":%.1f,\"ldr\":%d,\"ldr_min\":%d,"
                "\"ldr_max\":%d,\"oled\":%s,\"i2c\":%d,\"led\":-1,\"state\":\"%s\","
                "\"wifi\":%s,\"mqtt\":%s,\"dark\":%s,\"bed\":\"%s\"}\n",
                (unsigned long)(millis() / 1000), (unsigned long)uartOk,
                (unsigned long)uartBad, lastLabel < 0 ? "-" : LABEL_NAME[lastLabel], lastConf,
                distCm, (int)ldrSmooth, ldrMin, ldrMax, oledOk ? "true" : "false",
                oledOk ? 1 : 0, STATE_NAME[state],
                WiFi.status() == WL_CONNECTED ? "true" : "false",
                mqtt.connected() ? "true" : "false", dark ? "true" : "false", bedId.c_str());
}

void setup() {
  Serial.begin(115200);
  Serial2.setRxBufferSize(1024);
  Serial2.begin(115200, SERIAL_8N1, RX2_PIN, TX2_PIN);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  pinMode(LED_PROSES, OUTPUT);
  pinMode(LED_KIRIM, OUTPUT);
  pinMode(LED_HANGAT, OUTPUT);
  analogReadResolution(12);
  delay(200);
  Serial.println("\n===== SignCare node kasur (ESP32 DevKit) =====");

  Wire.begin(SDA_PIN, SCL_PIN);
  oledOk = oled.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  Serial.printf("[oled] %s\n", oledOk ? "OK" : "TIDAK TERDETEKSI (cek SDA 21, SCL 22)");

  loadPrefs();
  mqtt.setBufferSize(512);
  mqtt.setSocketTimeout(15);  // broker publik kadang lambat membalas CONNACK (rc=-4)
  mqtt.setKeepAlive(30);
  mqtt.setCallback(onMqtt);
  if (wifiSsid.isEmpty())
    Serial.println("[wifi] belum diatur: ketik 'wifi' lalu Enter untuk mengisi SSID & password");
  Serial.printf("[info] kasur %s, gate HC-SR04 %s\n", bedId.c_str(),
                ENABLE_HCSR04_GATE ? "aktif" : "mati");
}

void loop() {
  handleSerial();
  pollUart();
  readSensors();
  maintainNetwork();
  mqtt.loop();
  pollUart();
  updateStateTimers();

  static uint32_t lastStatus = 0;
  if (millis() - lastStatus >= STATUS_EVERY_MS) {
    lastStatus = millis();
    publishStatus();
  }
  updateLeds();
  drawOled();
  reportJson();
  delay(5);
}
