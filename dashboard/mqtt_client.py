"""Klien MQTT latar belakang untuk komunikasi dua arah ESP32 DevKit <-> Dashboard Streamlit."""

from __future__ import annotations

import json
import ssl
import threading
import uuid
from typing import Any

import paho.mqtt.client as mqtt

from config import (
    ACTIONABLE_LABELS,
    LABEL_PRIORITY,
    MQTT_BROKER,
    MQTT_PASSWORD,
    MQTT_PORT,
    MQTT_TOPIC_PREFIX,
    MQTT_USERNAME,
    MQTT_USE_TLS,
)
from storage import acknowledge_bed_calls, record_call, upsert_bed_status
from telegram_alert import send_telegram_alert


class SignCareMQTTClient:
    """Manajer koneksi MQTT yang berjalan di background thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._client: mqtt.Client | None = None
        self.connected: bool = False
        self.last_error: str = ""
        self.broker: str = MQTT_BROKER
        self.port: int = MQTT_PORT
        self.topic_prefix: str = MQTT_TOPIC_PREFIX
        self.use_tls: bool = MQTT_USE_TLS
        self.username: str = MQTT_USERNAME
        self.password: str = MQTT_PASSWORD

    def connect(
        self,
        broker: str | None = None,
        port: int | None = None,
        topic_prefix: str | None = None,
        use_tls: bool | None = None,
        username: str | None = None,
        password: str | None = None,
    ) -> tuple[bool, str]:
        """Hubungkan ke broker MQTT Online dan subscribe ke topik call & status."""
        with self._lock:
            self._disconnect_unlocked()

            self.broker = (broker or self.broker).strip()
            self.port = int(port or self.port)
            self.topic_prefix = (topic_prefix or self.topic_prefix).strip().rstrip("/")
            if use_tls is not None:
                self.use_tls = use_tls
            if username is not None:
                self.username = username
            if password is not None:
                self.password = password

            client_id = f"signcare-nurse-station-{uuid.uuid4().hex[:8]}"
            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
            )

            if self.username:
                client.username_pw_set(self.username, self.password)
            if self.use_tls:
                client.tls_set(cert_reqs=ssl.CERT_REQUIRED)

            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.on_message = self._on_message

            try:
                client.connect_async(self.broker, self.port, keepalive=30)
                client.loop_start()
                self._client = client
                self.last_error = ""
                return True, f"Menghubungkan ke {self.broker}:{self.port}..."
            except Exception as exc:
                self.connected = False
                self.last_error = str(exc)
                return False, f"Gagal inisialisasi MQTT: {exc}"

    def disconnect(self) -> None:
        with self._lock:
            self._disconnect_unlocked()

    def _disconnect_unlocked(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
        self.connected = False

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        if reason_code == 0:
            self.connected = True
            self.last_error = ""
            client.subscribe(f"{self.topic_prefix}/+/call", qos=1)
            client.subscribe(f"{self.topic_prefix}/+/status", qos=1)
        else:
            self.connected = False
            self.last_error = f"Koneksi ditolak broker (code={reason_code})"

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        self.connected = False
        if reason_code != 0:
            self.last_error = f"Terputus dari broker (code={reason_code})"

    def _on_message(
        self,
        client: mqtt.Client,
        userdata: Any,
        msg: mqtt.MQTTMessage,
    ) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
            if not isinstance(payload, dict):
                return
        except (UnicodeDecodeError, json.JSONDecodeError):
            return

        parts = msg.topic.split("/")
        if len(parts) < 2:
            return
        topic_bed_id = parts[-2]
        event_type = parts[-1]
        payload.setdefault("bed_id", topic_bed_id)

        if event_type == "call":
            label = str(payload.get("label", "")).strip()
            if label not in ACTIONABLE_LABELS:
                return
            payload["priority"] = payload.get("priority") or LABEL_PRIORITY[label]
            record_call(payload, source="mqtt")
            send_telegram_alert(payload)
        elif event_type == "status":
            upsert_bed_status(payload, source="mqtt")

    def publish_ack(self, bed_id: str, call_id: int | None = None) -> tuple[bool, str]:
        """Kirim balasan 'Menuju' ke node kasur sesuai kontrak PRD Section 5.2."""
        acked_at = acknowledge_bed_calls(bed_id=bed_id, call_id=call_id)
        ack_payload = {
            "bed_id": bed_id,
            "action": "Menuju",
            "message": "Perawat sedang menuju",
            "nurse_timestamp": acked_at,
        }

        with self._lock:
            if self._client is None or not self.connected:
                return (
                    True,
                    "Status ditandai 'Menuju' di log lokal (MQTT belum tersambung).",
                )
            topic = f"{self.topic_prefix}/{bed_id}/ack"
            info = self._client.publish(topic, json.dumps(ack_payload), qos=1)
            if info.rc == mqtt.MQTT_ERR_SUCCESS:
                return True, f"Balasan 'Menuju' terkirim ke {topic}."
            return False, f"Gagal publish balasan ke {topic} (rc={info.rc})."
