#pragma once

// Salin file ini menjadi include/secrets.h lalu isi Wi-Fi sebelum uji MQTT Live.
// File include/secrets.h sudah masuk .gitignore agar password tidak ter-commit.

#define WIFI_SSID "NAMA_WIFI_ATAU_HOTSPOT"
#define WIFI_PASSWORD "PASSWORD_WIFI"

#define MQTT_BROKER "broker.hivemq.com"
#define MQTT_PORT 1883
#define MQTT_USERNAME ""
#define MQTT_PASSWORD ""
#define MQTT_TOPIC_PREFIX "signcare/bed"

#define BED_ID "Kasur-3"
