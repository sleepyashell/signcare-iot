// SignCare - FIRMWARE INFERENSI ESP32-CAM (model FOMO Edge Impulse, dataset v3).
//
// Alur per frame:
//   1. Ambil JPEG 320x240 dengan setelan sensor yang SAMA dengan firmware rekam dataset.
//   2. Decode ke RGB888, lalu SQUASH (resize tanpa crop) ke 96x96, sama seperti impulse
//      Edge Impulse (96x96, Squash, Grayscale). Konversi grayscale dilakukan SDK.
//   3. Jalankan model FOMO. Kotak dengan nilai tertinggi >= ambang dipakai sebagai label.
//   4. Kirim satu baris "#LABEL,CONF\n" lewat U0T (Serial) ke ESP32 DevKit (RX2 = GPIO 16).
//      Tidak ada tangan terdeteksi -> "#Netral,<1 - skor tertinggi>".
//
// Baris lain (log, diawali "[ei]") diabaikan DevKit karena tidak diawali '#'.
// PREVIEW_WIFI 1: halaman pratinjau di jaringan lokal (gambar kamera + kotak deteksi) untuk
// mengatur posisi kamera dan menguji pose. Wi-Fi memakai simpanan yang sama dengan firmware
// rekam (namespace NVS "wifi"); kalau kosong/gagal -> hotspot "SignCare-CAM" (192.168.4.1).
// Untuk alat final set PREVIEW_WIFI 0: sesuai PRD, gambar tidak keluar dari ESP32-CAM.

#include <Arduino.h>
#include <signcare-fomo-v3-final_inferencing.h>
#include "edge-impulse-sdk/dsp/image/image.hpp"
#include "esp_camera.h"
#include "img_converters.h"

#define PREVIEW_WIFI 1
#if PREVIEW_WIFI
#include <WiFi.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include "esp_http_server.h"
#endif

// ---- Pin kamera AI Thinker ESP32-CAM ----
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
#define FLASH_LED_GPIO 4

// Ambang skor kotak FOMO untuk dianggap isyarat (default impulse = 0.5).
#define DETECT_THRESHOLD 0.5f
// 1 = cetak log per frame (waktu DSP/NN, jumlah kotak). Log tidak diawali '#'.
#define DEBUG_LOG 1

static const int SRC_W = 320, SRC_H = 240;
static uint8_t *rgbBuf = nullptr;  // 320x240x3 (PSRAM)
static uint8_t *inBuf = nullptr;   // 96x96x3 hasil squash

#if PREVIEW_WIFI
static const char *AP_SSID = "SignCare-CAM";
static const char *AP_PASS = "signcare123";
static const char *MDNS_NAME = "signcare-cam";
static const size_t JPG_MAX = 60 * 1024;
static uint8_t *lastJpg = nullptr;  // salinan JPEG terakhir untuk halaman pratinjau
static size_t lastJpgLen = 0;
static char lastStatus[768] = "{}";  // JSON hasil inferensi terakhir
static SemaphoreHandle_t prevLock;
static Preferences prefs;
static uint32_t restartAtMs = 0;
static volatile bool aimMode = false;
static uint8_t flashLevel = 0;
static String previewUrl;  // dicetak berkala lewat U0T supaya DevKit/laptop tahu alamatnya  // true = inferensi dijeda, video lancar di :81/stream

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

static bool queryArg(httpd_req_t *req, const char *key, char *out, size_t outLen) {
  char q[256];
  if (httpd_req_get_url_query_str(req, q, sizeof(q)) != ESP_OK) return false;
  if (httpd_query_key_value(q, key, out, outLen) != ESP_OK) return false;
  urlDecode(out);
  return true;
}

static const char INDEX_HTML[] = R"HTML(<!DOCTYPE html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>SignCare-CAM Inferensi</title>
<style>body{margin:0;font:15px system-ui,sans-serif;background:#111;color:#eee;padding:16px}
h1{font-size:18px;margin:0 0 10px}#wrap{position:relative;width:100%;max-width:640px;aspect-ratio:4/3;background:#000}
#img{width:100%;height:100%;display:block}#mode{margin:0 0 10px}.box{position:absolute;border:3px solid #2ee59d;box-sizing:border-box}
.box span{position:absolute;left:-3px;top:-22px;background:#2ee59d;color:#000;font:600 12px system-ui;padding:2px 5px;white-space:nowrap}
#label{font-size:34px;font-weight:700;margin:12px 0 2px}#info{color:#aaa;font-size:13px}
details{margin-top:18px;color:#aaa}input,button{font:14px system-ui;padding:6px;margin:4px 4px 0 0}</style></head><body>
<h1>SignCare-CAM - inferensi langsung</h1><button id="mode" onclick="toggle()">Mode atur posisi (video lancar)</button><div id="wrap"><img id="img" alt="kamera"></div>
<div id="label">-</div><div id="info">menunggu data...</div>
<h3 style="font-size:15px;margin:18px 0 6px">Setelan kamera</h3>
<table style="color:#ccc;font-size:14px">
<tr><td>Flash</td><td><input id="f" type="range" min="0" max="255" value="0"></td><td><b id="fv">0</b></td></tr>
<tr><td>Exposure (ae_level)</td><td><input data-v="ae_level" type="range" min="-2" max="2"></td><td><b></b></td></tr>
<tr><td>Gain maks (0=2x..6=128x)</td><td><input data-v="gainceiling" type="range" min="0" max="6"></td><td><b></b></td></tr>
<tr><td>Brightness</td><td><input data-v="brightness" type="range" min="-2" max="2"></td><td><b></b></td></tr>
<tr><td>Contrast</td><td><input data-v="contrast" type="range" min="-2" max="2"></td><td><b></b></td></tr>
<tr><td>Saturation</td><td><input data-v="saturation" type="range" min="-2" max="2"></td><td><b></b></td></tr>
<tr><td>AEC DSP (aec2)</td><td><input data-v="aec2" type="checkbox"></td><td></td></tr></table>
<button onclick="dataset()">Kembali ke setelan dataset</button>
<p style="color:#999;font-size:13px">Model dilatih dengan setelan dataset (exposure 2, gain 3, brightness 1, contrast 0, aec2 on, flash off).
Setelan berbeda bisa menurunkan akurasi. Setelan kembali ke dataset saat ESP32-CAM di-reset.</p>
<details><summary>Wi-Fi kamera</summary><form action="/wifi"><input name="ssid" placeholder="Nama Wi-Fi">
<input name="pass" type="password" placeholder="Password"><button>Simpan & restart</button></form>
<button onclick="fetch('/wifi?reset=1')">Hapus Wi-Fi (kembali ke hotspot)</button></details>
<script>const W=document.getElementById('wrap'),I=document.getElementById('img');let aim=false;
function toggle(){aim=!aim;const b=document.getElementById('mode');W.querySelectorAll('.box').forEach(x=>x.remove());if(aim){I.onload=I.onerror=null;I.src='http://'+location.hostname+':81/stream';b.textContent='Kembali ke uji model';document.getElementById('label').textContent='Mode atur posisi';document.getElementById('info').textContent='Model dijeda. Atur kamera: kepala di kiri frame, tangan di dahi tidak terpotong.'}else{I.src='';b.textContent='Mode atur posisi (video lancar)';setTimeout(tick,600)}}
async function tick(){if(aim)return;try{const s=await(await fetch('/status')).json();
document.getElementById('label').textContent=s.label+' '+s.conf.toFixed(2);
document.getElementById('info').textContent=`${s.ms} ms per frame - ${s.boxes.length} kotak - frame #${s.n}`;
await new Promise(r=>{I.onload=I.onerror=r;I.src='/jpg?n='+s.n});
W.querySelectorAll('.box').forEach(b=>b.remove());
for(const b of s.boxes){const d=document.createElement('div');d.className='box';
d.style.left=b.x/96*100+'%';d.style.top=b.y/96*100+'%';d.style.width=b.w/96*100+'%';d.style.height=b.h/96*100+'%';
d.innerHTML=`<span>${b.label} ${b.v.toFixed(2)}</span>`;W.appendChild(d)}}catch(e){}
if(!aim)setTimeout(tick,300)}tick();
const F=document.getElementById('f'),FV=document.getElementById('fv'),ctl=[...document.querySelectorAll('[data-v]')];
const lb=e=>e.closest('tr').querySelector('b'),vl=e=>e.type==='checkbox'?(e.checked?1:0):e.value;
const send=(k,x)=>fetch('/sensor?var='+k+'&val='+x);
F.oninput=()=>FV.textContent=F.value;F.onchange=()=>fetch('/flash?level='+F.value);
ctl.forEach(e=>{e.oninput=()=>{const b=lb(e);if(b)b.textContent=vl(e)};e.onchange=()=>send(e.dataset.v,vl(e))});
function loadCam(){fetch('/cam').then(r=>r.json()).then(j=>{F.value=j.flash;FV.textContent=j.flash;
ctl.forEach(e=>{const x=j[e.dataset.v];if(x===undefined)return;if(e.type==='checkbox')e.checked=!!x;else{e.value=x;const b=lb(e);if(b)b.textContent=x}})})}
async function dataset(){const d={ae_level:2,gainceiling:3,brightness:1,contrast:0,saturation:0,aec2:1};
for(const[k,x]of Object.entries(d))await send(k,x);await fetch('/flash?level=0');loadCam()}
loadCam();</script></body></html>)HTML";

static esp_err_t indexHandler(httpd_req_t *req) {
  httpd_resp_set_type(req, "text/html");
  return httpd_resp_send(req, INDEX_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t jpgHandler(httpd_req_t *req) {
  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  xSemaphoreTake(prevLock, portMAX_DELAY);
  esp_err_t r = lastJpgLen ? httpd_resp_send(req, (const char *)lastJpg, lastJpgLen)
                           : httpd_resp_send_404(req);
  xSemaphoreGive(prevLock);
  return r;
}

static esp_err_t statusHandler(httpd_req_t *req) {
  char buf[sizeof(lastStatus)];
  xSemaphoreTake(prevLock, portMAX_DELAY);
  strcpy(buf, lastStatus);
  xSemaphoreGive(prevLock);
  httpd_resp_set_type(req, "application/json");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, buf, HTTPD_RESP_USE_STRLEN);
}

// Video MJPEG lancar untuk mengatur posisi kamera. Selama ada penonton, inferensi dijeda.
#define PART_BOUNDARY "signcareframe"
static esp_err_t streamHandler(httpd_req_t *req) {
  httpd_resp_set_type(req, "multipart/x-mixed-replace;boundary=" PART_BOUNDARY);
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  aimMode = true;
  delay(1200);  // tunggu frame inferensi yang sedang berjalan selesai
  esp_err_t res = ESP_OK;
  char part[64];
  while (res == ESP_OK) {
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) break;
    size_t hl = snprintf(part, sizeof(part), "\r\n--" PART_BOUNDARY
                         "\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n", fb->len);
    res = httpd_resp_send_chunk(req, part, hl);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)fb->buf, fb->len);
    esp_camera_fb_return(fb);
  }
  aimMode = false;
  return res;
}

static void setFlash(int level) {
  flashLevel = (uint8_t)constrain(level, 0, 255);
  ledcWrite(FLASH_LED_GPIO, flashLevel);
}

static bool applySensor(const char *var, int val) {
  sensor_t *s = esp_camera_sensor_get();
  if (!s) return false;
  if (!strcmp(var, "ae_level")) return s->set_ae_level(s, constrain(val, -2, 2)) == 0;
  if (!strcmp(var, "gainceiling"))
    return s->set_gainceiling(s, (gainceiling_t)constrain(val, 0, 6)) == 0;
  if (!strcmp(var, "brightness")) return s->set_brightness(s, constrain(val, -2, 2)) == 0;
  if (!strcmp(var, "contrast")) return s->set_contrast(s, constrain(val, -2, 2)) == 0;
  if (!strcmp(var, "saturation")) return s->set_saturation(s, constrain(val, -2, 2)) == 0;
  if (!strcmp(var, "aec2")) return s->set_aec2(s, val ? 1 : 0) == 0;
  return false;
}

// /sensor?var=..&val=..  ubah setelan sensor (tidak disimpan, kembali ke setelan dataset saat reset)
static esp_err_t sensorHandler(httpd_req_t *req) {
  char var[16], val[8];
  if (!queryArg(req, "var", var, sizeof(var)) || !queryArg(req, "val", val, sizeof(val)) ||
      !applySensor(var, atoi(val))) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "gagal");
    return ESP_FAIL;
  }
  Serial.printf("[cam] setelan %s = %s\n", var, val);
  return httpd_resp_send(req, "ok", HTTPD_RESP_USE_STRLEN);
}

// /flash?level=0..255
static esp_err_t flashHandler(httpd_req_t *req) {
  char v[8];
  if (queryArg(req, "level", v, sizeof(v))) setFlash(atoi(v));
  return httpd_resp_send(req, "ok", HTTPD_RESP_USE_STRLEN);
}

// /cam  nilai setelan sensor sekarang (untuk mengisi slider)
static esp_err_t camHandler(httpd_req_t *req) {
  sensor_t *s = esp_camera_sensor_get();
  char buf[200];
  snprintf(buf, sizeof(buf),
           "{\"flash\":%u,\"ae_level\":%d,\"gainceiling\":%d,\"brightness\":%d,"
           "\"contrast\":%d,\"saturation\":%d,\"aec2\":%d}",
           flashLevel, s->status.ae_level, (int)s->status.gainceiling, s->status.brightness,
           s->status.contrast, s->status.saturation, s->status.aec2 ? 1 : 0);
  httpd_resp_set_type(req, "application/json");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  return httpd_resp_send(req, buf, HTTPD_RESP_USE_STRLEN);
}

// /wifi?ssid=..&pass=..  simpan lalu restart;  /wifi?reset=1  hapus lalu restart (hotspot)
static esp_err_t wifiHandler(httpd_req_t *req) {
  char reset[4], ssid[33], pass[65];
  prefs.begin("wifi", false);
  if (queryArg(req, "reset", reset, sizeof(reset))) {
    prefs.clear();
  } else if (queryArg(req, "ssid", ssid, sizeof(ssid)) && ssid[0]) {
    if (!queryArg(req, "pass", pass, sizeof(pass))) pass[0] = 0;
    prefs.putString("ssid", ssid);
    prefs.putString("pass", pass);
  } else {
    prefs.end();
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "butuh ssid atau reset=1");
    return ESP_FAIL;
  }
  prefs.end();
  restartAtMs = millis() + 800;
  return httpd_resp_send(req, "ok, kamera restart", HTTPD_RESP_USE_STRLEN);
}

static void startPreview() {
  prevLock = xSemaphoreCreateMutex();
  lastJpg = (uint8_t *)ps_malloc(JPG_MAX);
  prefs.begin("wifi", true);
  String ssid = prefs.getString("ssid", ""), pass = prefs.getString("pass", "");
  prefs.end();
  bool sta = false;
  if (ssid.length()) {
    Serial.printf("[wifi] menghubungkan ke '%s'", ssid.c_str());
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.begin(ssid.c_str(), pass.c_str());
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
      delay(500);
      Serial.print('.');
    }
    Serial.println();
    sta = WiFi.status() == WL_CONNECTED;
    if (!sta) WiFi.disconnect(true);
  }
  if (sta) {
    if (MDNS.begin(MDNS_NAME)) MDNS.addService("http", "tcp", 80);
    previewUrl = "http://" + WiFi.localIP().toString();
    Serial.printf("[wifi] pratinjau: %s  (atau http://%s.local)\n", previewUrl.c_str(), MDNS_NAME);
  } else {
    WiFi.mode(WIFI_AP);
    WiFi.softAP(AP_SSID, AP_PASS);
    WiFi.setSleep(false);
    previewUrl = "http://" + WiFi.softAPIP().toString();
    Serial.printf("[wifi] hotspot '%s' aktif, pratinjau: %s\n", AP_SSID, previewUrl.c_str());
  }
  httpd_handle_t h = nullptr;
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  if (httpd_start(&h, &cfg) == ESP_OK) {
    httpd_uri_t uris[] = {
        {"/", HTTP_GET, indexHandler, nullptr},
        {"/jpg", HTTP_GET, jpgHandler, nullptr},
        {"/status", HTTP_GET, statusHandler, nullptr},
        {"/wifi", HTTP_GET, wifiHandler, nullptr},
        {"/sensor", HTTP_GET, sensorHandler, nullptr},
        {"/flash", HTTP_GET, flashHandler, nullptr},
        {"/cam", HTTP_GET, camHandler, nullptr},
    };
    for (auto &u : uris) httpd_register_uri_handler(h, &u);
  }
  httpd_handle_t hs = nullptr;
  httpd_config_t scfg = HTTPD_DEFAULT_CONFIG();
  scfg.server_port = 81;
  scfg.ctrl_port = 32769;
  if (httpd_start(&hs, &scfg) == ESP_OK) {
    httpd_uri_t su = {"/stream", HTTP_GET, streamHandler, nullptr};
    httpd_register_uri_handler(hs, &su);
  }
}
#endif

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
  c.pixel_format = PIXFORMAT_JPEG;  // sama dengan dataset: JPEG kualitas 12
  c.frame_size = FRAMESIZE_QVGA;
  c.jpeg_quality = 12;
  c.fb_count = 1;
  c.fb_location = CAMERA_FB_IN_PSRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  if (esp_camera_init(&c) != ESP_OK) return false;

  // Setelan sensor = firmware rekam dataset (src/capture), supaya gambar mirip data latih.
  sensor_t *s = esp_camera_sensor_get();
  s->set_framesize(s, FRAMESIZE_QVGA);
  s->set_whitebal(s, 1);
  s->set_awb_gain(s, 1);
  s->set_exposure_ctrl(s, 1);
  s->set_gain_ctrl(s, 1);
  s->set_aec2(s, 1);
  s->set_ae_level(s, 2);
  s->set_gainceiling(s, GAINCEILING_16X);
  s->set_brightness(s, 1);
  s->set_lenc(s, 1);
  return true;
}

// Callback SDK: piksel ke-i sebagai float 0xRRGGBB (SDK yang mengubah ke grayscale).
static int getData(size_t offset, size_t length, float *out) {
  size_t p = offset * 3;
  for (size_t i = 0; i < length; i++, p += 3) {
    out[i] = (float)((inBuf[p] << 16) | (inBuf[p + 1] << 8) | inBuf[p + 2]);
  }
  return 0;
}

static void sendLabel(const char *label, float conf) {
  Serial.printf("#%s,%.2f\n", label, conf);
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("[ei] SignCare-CAM mode inferensi (FOMO v3)");

  bool camOk = false;
  for (int attempt = 1; attempt <= 3 && !camOk; attempt++) {
    camOk = initCamera();
    if (!camOk) {
      Serial.printf("[ei] init kamera gagal, coba ulang (%d/3)\n", attempt);
      esp_camera_deinit();
      pinMode(PWDN_GPIO_NUM, OUTPUT);
      digitalWrite(PWDN_GPIO_NUM, HIGH);
      delay(200);
      digitalWrite(PWDN_GPIO_NUM, LOW);
      delay(200);
    }
  }
  rgbBuf = (uint8_t *)ps_malloc(SRC_W * SRC_H * 3);
  inBuf = (uint8_t *)malloc(EI_CLASSIFIER_INPUT_WIDTH * EI_CLASSIFIER_INPUT_HEIGHT * 3);
  if (!camOk || !rgbBuf || !inBuf) {
    Serial.println("[ei] GAGAL: kamera atau memori tidak siap. Cek kabel pita, lalu RESET.");
    while (true) {
      sendLabel("CAM_ERR", 0.0f);
      delay(2000);
    }
  }
#if PREVIEW_WIFI
  ledcAttachChannel(FLASH_LED_GPIO, 5000, 8, 7);  // channel 7: tidak bentrok dengan XCLK kamera
  setFlash(0);
  startPreview();
#else
  pinMode(FLASH_LED_GPIO, OUTPUT);
  digitalWrite(FLASH_LED_GPIO, LOW);
#endif
  Serial.printf("[ei] model %dx%d, %d label, ambang %.2f\n", EI_CLASSIFIER_INPUT_WIDTH,
                EI_CLASSIFIER_INPUT_HEIGHT, EI_CLASSIFIER_LABEL_COUNT, DETECT_THRESHOLD);
}

void loop() {
#if PREVIEW_WIFI
  if (restartAtMs && (int32_t)(millis() - restartAtMs) >= 0) ESP.restart();
  static uint32_t lastUrlMs = 0;
  if (millis() - lastUrlMs > 10000) {  // supaya DevKit/laptop yang baru tersambung tetap tahu alamatnya
    lastUrlMs = millis();
    Serial.printf("[wifi] pratinjau: %s\n", previewUrl.c_str());
  }
  if (aimMode) {  // video atur posisi sedang ditonton: jangan rebut frame kamera
    delay(50);
    return;
  }
#endif
  uint32_t t0 = millis();
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    Serial.println("[ei] gagal ambil frame");
    delay(100);
    return;
  }
#if PREVIEW_WIFI
  if (lastJpg && fb->len <= JPG_MAX) {
    xSemaphoreTake(prevLock, portMAX_DELAY);
    memcpy(lastJpg, fb->buf, fb->len);
    lastJpgLen = fb->len;
    xSemaphoreGive(prevLock);
  }
  if (restartAtMs && (int32_t)(millis() - restartAtMs) >= 0) ESP.restart();
#endif
  bool ok = fb->width == SRC_W && fb->height == SRC_H &&
            fmt2rgb888(fb->buf, fb->len, fb->format, rgbBuf);
  esp_camera_fb_return(fb);
  if (!ok) {
    Serial.println("[ei] gagal decode JPEG");
    return;
  }

  // fmt2rgb888 menghasilkan urutan BGR; tukar ke RGB sebelum resize.
  for (size_t i = 0; i < (size_t)SRC_W * SRC_H * 3; i += 3) {
    uint8_t b = rgbBuf[i];
    rgbBuf[i] = rgbBuf[i + 2];
    rgbBuf[i + 2] = b;
  }
  // Squash 320x240 -> 96x96 tanpa crop (sama dengan "Squash" di impulse).
  ei::image::processing::resize_image(rgbBuf, SRC_W, SRC_H, inBuf, EI_CLASSIFIER_INPUT_WIDTH,
                                      EI_CLASSIFIER_INPUT_HEIGHT, 3);
  uint32_t tPre = millis() - t0;

  ei::signal_t signal;
  signal.total_length = EI_CLASSIFIER_INPUT_WIDTH * EI_CLASSIFIER_INPUT_HEIGHT;
  signal.get_data = &getData;
  ei_impulse_result_t result = {0};
  EI_IMPULSE_ERROR err = run_classifier(&signal, &result, false);
  if (err != EI_IMPULSE_OK) {
    Serial.printf("[ei] run_classifier error %d\n", err);
    return;
  }

  const char *best = nullptr;
  float bestVal = 0.0f;
  int nBoxes = 0;
  for (uint32_t i = 0; i < result.bounding_boxes_count; i++) {
    const ei_impulse_result_bounding_box_t &bb = result.bounding_boxes[i];
    if (bb.value <= 0.0f) continue;
    nBoxes++;
    if (bb.value > bestVal) {
      bestVal = bb.value;
      best = bb.label;
    }
  }

  if (best && bestVal >= DETECT_THRESHOLD) sendLabel(best, bestVal);
  else sendLabel("Netral", 1.0f - bestVal);

#if PREVIEW_WIFI
  {
    static uint32_t frameNo = 0;
    char js[sizeof(lastStatus)];
    const char *lab = (best && bestVal >= DETECT_THRESHOLD) ? best : "Netral";
    float conf = (best && bestVal >= DETECT_THRESHOLD) ? bestVal : 1.0f - bestVal;
    int n = snprintf(js, sizeof(js), "{\"n\":%lu,\"label\":\"%s\",\"conf\":%.2f,\"ms\":%lu,\"boxes\":[",
                     (unsigned long)++frameNo, lab, conf, (unsigned long)(millis() - t0));
    bool first = true;
    for (uint32_t i = 0; i < result.bounding_boxes_count && n < (int)sizeof(js) - 100; i++) {
      const ei_impulse_result_bounding_box_t &bb = result.bounding_boxes[i];
      if (bb.value <= 0.0f) continue;
      n += snprintf(js + n, sizeof(js) - n, "%s{\"label\":\"%s\",\"v\":%.2f,\"x\":%u,\"y\":%u,\"w\":%u,\"h\":%u}",
                    first ? "" : ",", bb.label, bb.value, (unsigned)bb.x, (unsigned)bb.y,
                    (unsigned)bb.width, (unsigned)bb.height);
      first = false;
    }
    snprintf(js + n, sizeof(js) - n, "]}");
    xSemaphoreTake(prevLock, portMAX_DELAY);
    strcpy(lastStatus, js);
    xSemaphoreGive(prevLock);
  }
#endif

#if DEBUG_LOG
  Serial.printf("[ei] pre %lu ms, dsp %d ms, nn %d ms, total %lu ms, kotak %d, terbaik %s %.2f\n",
                (unsigned long)tPre, result.timing.dsp, result.timing.classification,
                (unsigned long)(millis() - t0), nBoxes, best ? best : "-", bestVal);
#endif
}
