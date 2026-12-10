// SignCare - ESP32-CAM mode rekam dataset (PRD 6.1: mode rekam terpisah dari mode pakai).
//
// Wi-Fi (fitur digabung dari firmware PillPulse-CAM):
//   - Kalau sudah pernah disimpan Wi-Fi (lewat form di halaman preview), ESP32-CAM konek
//     ke Wi-Fi itu. Laptop tetap dapat internet selama rekam. IP tampil di Serial Monitor,
//     atau coba http://signcare-cam.local
//   - Kalau belum ada / gagal konek 15 detik -> buat hotspot sendiri:
//       SSID SignCare-CAM, password signcare123, alamat http://192.168.4.1
//   Password Wi-Fi hanya disimpan di flash ESP32-CAM (NVS), tidak ada di source code.
//
// Endpoint port 80:
//   /         halaman preview (untuk mengatur posisi kamera 50-80 cm)
//   /capture  satu frame JPEG (dipanggil skrip data/tools/capture.py)
//   /status   info JSON (Wi-Fi, frame, flash, setting sensor)
//   /flash?level=0..255     atur terang LED flash (0 = mati)
//   /sensor?var=..&val=..   framesize, ae_level, gainceiling, brightness, contrast, aec2
//   /wifi?ssid=..&pass=..   simpan Wi-Fi lalu restart;  /wifi?reset=1 -> hapus, balik ke hotspot
// Endpoint port 81:
//   /stream   video MJPEG untuk preview (server terpisah agar tidak memblok port 80)
//
// Foto hanya mengalir ke laptop perekam di jaringan lokal. Tidak ada yang dikirim ke
// MQTT/cloud (PRD Bagian 2, Privasi Kamera).

#include <Arduino.h>
#include <WiFi.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include "esp_camera.h"
#include "esp_http_server.h"

static const char *AP_SSID = "SignCare-CAM";
static const char *AP_PASS = "signcare123";  // minimal 8 karakter
static const char *MDNS_NAME = "signcare-cam";
static const uint32_t STA_TIMEOUT_MS = 15000;

// Pin kamera AI Thinker ESP32-CAM (OV2640)
#define PWDN_GPIO_NUM 32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM 0
#define SIOD_GPIO_NUM 26
#define SIOC_GPIO_NUM 27
#define Y9_GPIO_NUM 35
#define Y8_GPIO_NUM 34
#define Y7_GPIO_NUM 39
#define Y6_GPIO_NUM 36
#define Y5_GPIO_NUM 21
#define Y4_GPIO_NUM 19
#define Y3_GPIO_NUM 18
#define Y2_GPIO_NUM 5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM 23
#define PCLK_GPIO_NUM 22

// LED flash putih bawaan (GPIO 4). Diredupkan dengan PWM, default mati.
// Pakai channel LEDC 7 (timer 3) supaya tidak bentrok dengan XCLK kamera (channel 0, timer 0).
#define FLASH_LED_GPIO 4
#define FLASH_LEDC_CH 7
static uint8_t flashLevel = 0;  // 0 = mati, 255 = paling terang

static httpd_handle_t mainHttpd = nullptr;
static httpd_handle_t streamHttpd = nullptr;
static Preferences prefs;
static bool staMode = false;          // true = konek ke Wi-Fi rumah, false = hotspot sendiri
static uint32_t restartAtMs = 0;      // >0 -> restart setelah waktu ini (setelah simpan Wi-Fi)

static const char INDEX_HTML[] = R"HTML(<!DOCTYPE html>
<html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SignCare-CAM Preview</title>
<style>
body{font-family:system-ui,sans-serif;background:#111;color:#eee;margin:0;padding:16px}
.wrap{position:relative;display:inline-block}
img{display:block;width:640px;max-width:100%;background:#000}
.box{position:absolute;top:0;bottom:0;left:12.5%;right:12.5%;border:2px dashed #4ade80}
p{max-width:640px;line-height:1.4}
td{padding:3px 8px 3px 0}
button,select,input[type=text],input[type=password]{background:#222;color:#eee;border:1px solid #444;
  border-radius:6px;padding:5px 9px}
button{cursor:pointer}
#net{color:#8f8}
#msg{color:#fc6}
</style></head><body>
<h3>SignCare-CAM: preview mode rekam</h3>
<p id="net">...</p>
<div class="wrap"><img id="v" alt="preview"><div class="box"></div></div>
<p>Kotak hijau = area tengah persegi yang akan di-crop jadi 96x96 di Edge Impulse.
Pastikan tangan pasien selalu masuk kotak ini. Jarak kamera 50-80 cm, latar bantal/selimut.</p>
<table>
<tr><td>Resolusi</td><td colspan="2"><select data-v="framesize">
  <option value="5">QVGA 320x240 (untuk dataset, paling lancar)</option>
  <option value="6">HVGA 480x320</option>
  <option value="8">VGA 640x480 (tajam, lebih lambat)</option></select></td></tr>
<tr><td>Flash</td><td><input id="f" type="range" min="0" max="255" value="0" style="width:220px"></td>
<td><b id="fv">0</b> <button onclick="setF(0)">Off</button> <button onclick="setF(25)">Redup</button>
<button onclick="setF(80)">Sedang</button> <button onclick="setF(255)">Terang</button></td></tr>
<tr><td>Cahaya cepat</td><td colspan="2"><button onclick="preset(0)">Normal</button>
<button onclick="preset(1)">Terang</button> <button onclick="preset(2)">Maksimal</button></td></tr>
<tr><td>Exposure (ae_level)</td><td><input data-v="ae_level" type="range" min="-2" max="2"></td><td><b></b></td></tr>
<tr><td>Gain maks (0=2x..6=128x)</td><td><input data-v="gainceiling" type="range" min="0" max="6"></td><td><b></b></td></tr>
<tr><td>Brightness</td><td><input data-v="brightness" type="range" min="-2" max="2"></td><td><b></b></td></tr>
<tr><td>Contrast</td><td><input data-v="contrast" type="range" min="-2" max="2"></td><td><b></b></td></tr>
<tr><td>AEC DSP (aec2)</td><td><input data-v="aec2" type="checkbox"></td><td></td></tr>
</table>
<p style="color:#aaa">Gain tinggi = lebih terang tapi lebih noise. Solusi terbaik untuk gelap: tambah cahaya.
Setting kamera kembali ke default saat ESP32-CAM di-reset.</p>
<h4>Wi-Fi</h4>
<p><input id="ssid" type="text" placeholder="Nama Wi-Fi (2.4 GHz)">
<input id="pass" type="password" placeholder="Password Wi-Fi">
<button onclick="saveWifi()">Simpan &amp; konek</button>
<button onclick="resetWifi()">Kembali ke hotspot</button></p>
<p id="msg"></p>
<script>
const $=id=>document.getElementById(id);
const v=$('v');
const streamUrl='http://'+location.hostname+':81/stream';
function startStream(){v.src=streamUrl+'?t='+Date.now();}
v.onerror=()=>setTimeout(startStream,1000);
startStream();
const f=$('f'),fv=$('fv');
function setF(x){f.value=x;fv.textContent=x;fetch('/flash?level='+x);}
f.oninput=()=>{fv.textContent=f.value;};
f.onchange=()=>setF(f.value);
const ctl=[...document.querySelectorAll('[data-v]')];
const lbl=e=>e.closest('tr').querySelector('b');
const val=e=>e.type==='checkbox'?(e.checked?1:0):e.value;
function send(name,x){return fetch('/sensor?var='+name+'&val='+x);}
ctl.forEach(e=>{
  e.oninput=()=>{const b=lbl(e);if(b&&e.type==='range')b.textContent=val(e);};
  e.onchange=()=>send(e.dataset.v,val(e));
});
// preset ala PillPulse: Normal / Terang / Maksimal
const PRESETS=[{ae_level:0,brightness:0,gainceiling:2},{ae_level:1,brightness:1,gainceiling:3},
               {ae_level:2,brightness:1,gainceiling:4}];
async function preset(i){for(const[k,x]of Object.entries(PRESETS[i])){await send(k,x);}load();}
function load(){fetch('/status').then(r=>r.json()).then(j=>{
  f.value=j.flash;fv.textContent=j.flash;
  ctl.forEach(e=>{const x=j[e.dataset.v];if(x===undefined)return;
    if(e.type==='checkbox')e.checked=!!x;else{e.value=x;const b=lbl(e);if(b&&e.type==='range')b.textContent=x;}});
  $('net').textContent=j.wifi==='sta'
    ?'Tersambung ke Wi-Fi "'+j.ssid+'"  |  IP '+j.ip+'  |  http://signcare-cam.local'
    :'Mode hotspot "SignCare-CAM"  |  IP '+j.ip;
});}
load();
function saveWifi(){
  const s=$('ssid').value.trim(),p=$('pass').value;
  if(!s){$('msg').textContent='Isi nama Wi-Fi dulu.';return;}
  $('msg').textContent='Menyimpan & restart... IP baru tampil di Serial Monitor, atau buka http://signcare-cam.local';
  fetch('/wifi?ssid='+encodeURIComponent(s)+'&pass='+encodeURIComponent(p)).catch(()=>{});
}
function resetWifi(){
  $('msg').textContent='Menghapus Wi-Fi & restart ke hotspot SignCare-CAM (http://192.168.4.1)...';
  fetch('/wifi?reset=1').catch(()=>{});
}
</script></body></html>)HTML";

static void setFlash(int level) {
  flashLevel = (uint8_t)constrain(level, 0, 255);
  ledcWrite(FLASH_LED_GPIO, flashLevel);
}

static bool initCamera() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM;
  c.pin_d1 = Y3_GPIO_NUM;
  c.pin_d2 = Y4_GPIO_NUM;
  c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM;
  c.pin_d5 = Y7_GPIO_NUM;
  c.pin_d6 = Y8_GPIO_NUM;
  c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM;
  c.pin_pclk = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM;
  c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM;
  c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  // Buffer dialokasikan untuk ukuran terbesar yang ditawarkan (VGA), lalu langsung
  // diturunkan ke QVGA. Dengan begitu resolusi bisa diganti dari halaman tanpa overflow.
  c.frame_size = FRAMESIZE_VGA;
  c.jpeg_quality = 12;  // 0-63, makin kecil makin tajam (dan noise makin kelihatan)
  c.grab_mode = CAMERA_GRAB_LATEST;

  if (psramFound()) {
    c.fb_count = 2;
    c.fb_location = CAMERA_FB_IN_PSRAM;
  } else {
    c.frame_size = FRAMESIZE_QVGA;
    c.fb_count = 1;
    c.fb_location = CAMERA_FB_IN_DRAM;
  }

  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    Serial.printf("[cam] init kamera GAGAL: 0x%x\n", err);
    return false;
  }

  sensor_t *s = esp_camera_sensor_get();
  s->set_framesize(s, FRAMESIZE_QVGA);     // 320x240 untuk dataset (di-crop ke 96x96 di EI)
  s->set_whitebal(s, 1);
  s->set_awb_gain(s, 1);
  s->set_exposure_ctrl(s, 1);
  s->set_gain_ctrl(s, 1);
  // Default bawaan terlalu gelap untuk kamar/bangsal malam (gain maks 2x, AEC DSP mati).
  // Gain 16x = kompromi terang vs noise; naikkan dari slider kalau perlu.
  s->set_aec2(s, 1);                       // auto-exposure DSP (lebih agresif di ruang redup)
  s->set_ae_level(s, 2);                   // target exposure -2..2
  s->set_gainceiling(s, GAINCEILING_16X);  // penguatan maks
  s->set_brightness(s, 1);                 // -2..2
  s->set_lenc(s, 1);                       // koreksi lensa (sudut tidak terlalu gelap)
  return true;
}

// Setting sensor yang boleh diubah lewat /sensor?var=..&val=.. (dari halaman preview)
static bool applySensor(const char *var, int val) {
  sensor_t *s = esp_camera_sensor_get();
  if (!s) return false;
  if (!strcmp(var, "framesize")) {
    if (val != FRAMESIZE_QVGA && val != FRAMESIZE_HVGA && val != FRAMESIZE_VGA) return false;
    if (!psramFound() && val != FRAMESIZE_QVGA) return false;
    return s->set_framesize(s, (framesize_t)val) == 0;
  }
  if (!strcmp(var, "ae_level")) return s->set_ae_level(s, constrain(val, -2, 2)) == 0;
  if (!strcmp(var, "gainceiling"))
    return s->set_gainceiling(s, (gainceiling_t)constrain(val, 0, 6)) == 0;
  if (!strcmp(var, "brightness")) return s->set_brightness(s, constrain(val, -2, 2)) == 0;
  if (!strcmp(var, "contrast")) return s->set_contrast(s, constrain(val, -2, 2)) == 0;
  if (!strcmp(var, "aec2")) return s->set_aec2(s, val ? 1 : 0) == 0;
  return false;
}

static const char *frameName(framesize_t f) {
  switch (f) {
    case FRAMESIZE_QVGA: return "320x240";
    case FRAMESIZE_HVGA: return "480x320";
    case FRAMESIZE_VGA: return "640x480";
    default: return "lain";
  }
}

// Decode %XX dan '+' dari query string (nama/password Wi-Fi bisa berisi spasi/simbol)
static void urlDecode(char *s) {
  char *o = s;
  for (; *s; s++) {
    if (*s == '+') {
      *o++ = ' ';
    } else if (*s == '%' && isxdigit((unsigned char)s[1]) && isxdigit((unsigned char)s[2])) {
      char hex[3] = {s[1], s[2], 0};
      *o++ = (char)strtol(hex, nullptr, 16);
      s += 2;
    } else {
      *o++ = *s;
    }
  }
  *o = 0;
}

// Ambil nilai parameter query (?key=...) ke out (sudah di-decode). true kalau ada.
static bool queryArg(httpd_req_t *req, const char *key, char *out, size_t outLen) {
  char q[256];
  if (httpd_req_get_url_query_str(req, q, sizeof(q)) != ESP_OK) return false;
  if (httpd_query_key_value(q, key, out, outLen) != ESP_OK) return false;
  urlDecode(out);
  return true;
}

// ---------- handler port 80 ----------

static esp_err_t indexHandler(httpd_req_t *req) {
  httpd_resp_set_type(req, "text/html");
  return httpd_resp_send(req, INDEX_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t captureHandler(httpd_req_t *req) {
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  esp_err_t res = httpd_resp_send(req, (const char *)fb->buf, fb->len);
  esp_camera_fb_return(fb);
  return res;
}

static esp_err_t statusHandler(httpd_req_t *req) {
  sensor_t *s = esp_camera_sensor_get();
  String ip = staMode ? WiFi.localIP().toString() : WiFi.softAPIP().toString();
  String ssid = staMode ? WiFi.SSID() : String(AP_SSID);
  ssid.replace("\\", "\\\\");
  ssid.replace("\"", "\\\"");
  char buf[512];
  snprintf(buf, sizeof(buf),
           "{\"mode\":\"capture\",\"wifi\":\"%s\",\"ssid\":\"%s\",\"ip\":\"%s\","
           "\"frame\":\"%s\",\"framesize\":%d,\"psram\":%s,\"heap\":%u,\"flash\":%u,"
           "\"uptime_ms\":%lu,\"ae_level\":%d,\"gainceiling\":%d,\"brightness\":%d,"
           "\"contrast\":%d,\"aec2\":%d}",
           staMode ? "sta" : "ap", ssid.c_str(), ip.c_str(),
           frameName(s->status.framesize), (int)s->status.framesize,
           psramFound() ? "true" : "false", (unsigned)ESP.getFreeHeap(), flashLevel,
           (unsigned long)millis(), s->status.ae_level, (int)s->status.gainceiling,
           s->status.brightness, s->status.contrast, s->status.aec2 ? 1 : 0);
  httpd_resp_set_type(req, "application/json");
  return httpd_resp_send(req, buf, HTTPD_RESP_USE_STRLEN);
}

// /flash?level=0..255 -> atur terang LED flash, balas level yang berlaku
static esp_err_t flashHandler(httpd_req_t *req) {
  char v[8];
  if (queryArg(req, "level", v, sizeof(v))) setFlash(atoi(v));
  char out[8];
  snprintf(out, sizeof(out), "%u", flashLevel);
  return httpd_resp_send(req, out, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t sensorHandler(httpd_req_t *req) {
  char var[24], val[8];
  if (!queryArg(req, "var", var, sizeof(var)) || !queryArg(req, "val", val, sizeof(val))) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "butuh var & val");
    return ESP_FAIL;
  }
  if (!applySensor(var, atoi(val))) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "gagal");
    return ESP_FAIL;
  }
  return httpd_resp_send(req, "ok", HTTPD_RESP_USE_STRLEN);
}

// /wifi?ssid=..&pass=..  simpan lalu restart;  /wifi?reset=1  hapus lalu restart (hotspot)
static esp_err_t wifiHandler(httpd_req_t *req) {
  char reset[4], ssid[33], pass[65];
  if (queryArg(req, "reset", reset, sizeof(reset))) {
    prefs.begin("wifi", false);
    prefs.clear();
    prefs.end();
    Serial.println("[wifi] Wi-Fi dihapus, restart ke hotspot");
  } else if (queryArg(req, "ssid", ssid, sizeof(ssid)) && ssid[0]) {
    if (!queryArg(req, "pass", pass, sizeof(pass))) pass[0] = 0;
    prefs.begin("wifi", false);
    prefs.putString("ssid", ssid);
    prefs.putString("pass", pass);
    prefs.end();
    Serial.printf("[wifi] Wi-Fi '%s' disimpan, restart\n", ssid);
  } else {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "butuh ssid atau reset=1");
    return ESP_FAIL;
  }
  restartAtMs = millis() + 800;  // beri waktu respons terkirim
  return httpd_resp_send(req, "ok, restart", HTTPD_RESP_USE_STRLEN);
}

// ---------- handler port 81: MJPEG stream ----------

#define PART_BOUNDARY "signcareframe"
static const char *STREAM_TYPE = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char *STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char *STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

static esp_err_t streamHandler(httpd_req_t *req) {
  esp_err_t res = httpd_resp_set_type(req, STREAM_TYPE);
  if (res != ESP_OK) return res;
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");

  char part[64];
  while (true) {
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
      res = ESP_FAIL;
      break;
    }
    size_t hlen = snprintf(part, sizeof(part), STREAM_PART, fb->len);
    res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, part, hlen);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)fb->buf, fb->len);
    esp_camera_fb_return(fb);
    if (res != ESP_OK) break;  // browser menutup tab / pindah halaman
  }
  return res;
}

static void startServers() {
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.server_port = 80;
  cfg.ctrl_port = 32768;
  if (httpd_start(&mainHttpd, &cfg) == ESP_OK) {
    httpd_uri_t uris[] = {
        {"/", HTTP_GET, indexHandler, nullptr},
        {"/capture", HTTP_GET, captureHandler, nullptr},
        {"/status", HTTP_GET, statusHandler, nullptr},
        {"/flash", HTTP_GET, flashHandler, nullptr},
        {"/sensor", HTTP_GET, sensorHandler, nullptr},
        {"/wifi", HTTP_GET, wifiHandler, nullptr},
    };
    for (auto &u : uris) httpd_register_uri_handler(mainHttpd, &u);
  }

  httpd_config_t scfg = HTTPD_DEFAULT_CONFIG();
  scfg.server_port = 81;
  scfg.ctrl_port = 32769;
  if (httpd_start(&streamHttpd, &scfg) == ESP_OK) {
    httpd_uri_t s = {"/stream", HTTP_GET, streamHandler, nullptr};
    httpd_register_uri_handler(streamHttpd, &s);
  }
}

// Coba Wi-Fi tersimpan; kalau tidak ada / gagal -> hotspot SignCare-CAM
static void startWifi() {
  prefs.begin("wifi", true);
  String ssid = prefs.getString("ssid", "");
  String pass = prefs.getString("pass", "");
  prefs.end();

  if (ssid.length()) {
    Serial.printf("[wifi] menghubungkan ke '%s'", ssid.c_str());
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);  // matikan power-save Wi-Fi: latensi preview jauh lebih kecil
    WiFi.begin(ssid.c_str(), pass.c_str());
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < STA_TIMEOUT_MS) {
      delay(500);
      Serial.print('.');
    }
    Serial.println();
    if (WiFi.status() == WL_CONNECTED) {
      staMode = true;
      Serial.printf("[wifi] terhubung, buka http://%s  (atau http://%s.local)\n",
                    WiFi.localIP().toString().c_str(), MDNS_NAME);
      Serial.printf("[wifi] stream: http://%s:81/stream\n", WiFi.localIP().toString().c_str());
      if (MDNS.begin(MDNS_NAME)) MDNS.addService("http", "tcp", 80);
      return;
    }
    Serial.println("[wifi] gagal konek, pindah ke mode hotspot");
    WiFi.disconnect(true);
  }

  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASS);
  WiFi.setSleep(false);
  staMode = false;
  Serial.printf("[cam] hotspot '%s' aktif, buka http://%s\n", AP_SSID,
                WiFi.softAPIP().toString().c_str());
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[cam] SignCare-CAM mode rekam dataset");

  // Sensor kadang tidak merespons di boot pertama setelah upload: matikan-nyalakan
  // lewat PWDN lalu coba lagi, sebelum menyerah.
  bool camOk = false;
  for (int attempt = 1; attempt <= 3 && !camOk; attempt++) {
    camOk = initCamera();
    if (!camOk) {
      Serial.printf("[cam] coba ulang init kamera (%d/3)\n", attempt);
      esp_camera_deinit();
      pinMode(PWDN_GPIO_NUM, OUTPUT);
      digitalWrite(PWDN_GPIO_NUM, HIGH);
      delay(200);
      digitalWrite(PWDN_GPIO_NUM, LOW);
      delay(200);
    }
  }
  if (!camOk) {
    Serial.println("[cam] cek kabel pita kamera, lalu tekan RESET");
    while (true) delay(1000);
  }

  ledcAttachChannel(FLASH_LED_GPIO, 5000, 8, FLASH_LEDC_CH);
  setFlash(0);

  startWifi();
  startServers();
}

void loop() {
  if (restartAtMs && (int32_t)(millis() - restartAtMs) >= 0) ESP.restart();
  delay(100);  // semua kerja lain dilakukan task server HTTP
}
