"""Broker MQTT lokal untuk uji tanpa internet (laptop tersambung ke hotspot SignCare-CAM).

Menjalankan broker MQTT di laptop (port 1883) dan mengumumkan nama
`signcare-broker.local` lewat mDNS, supaya ESP32 DevKit (perintah `broker lokal`)
bisa menemukan laptop walaupun alamat IP-nya berubah.

Jalankan dari root repo:
    .venv\\Scripts\\python.exe dashboard\\local_broker.py
Lalu di dashboard (tab Koneksi) isi Alamat Server `localhost` dan klik Hubungkan.

Pertama kali dijalankan, Windows Firewall akan bertanya: izinkan untuk jaringan Private/Public,
kalau tidak DevKit tidak bisa masuk ke broker.
"""

from __future__ import annotations

import asyncio
import socket

import ifaddr
from amqtt.broker import Broker
from zeroconf import IPVersion, ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

PORT = 1883
MDNS_HOST = "signcare-broker.local."

CONFIG = {
    "listeners": {"default": {"type": "tcp", "bind": f"0.0.0.0:{PORT}"}},
    "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
}


def local_ipv4() -> list[str]:
    ips = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if isinstance(ip.ip, str) and not ip.ip.startswith(("127.", "169.254.")):
                ips.append(ip.ip)
    return sorted(set(ips))


def service_for(ips: list[str]) -> ServiceInfo:
    return ServiceInfo(
        "_mqtt._tcp.local.",
        "SignCare broker._mqtt._tcp.local.",
        addresses=[socket.inet_aton(i) for i in ips],
        port=PORT,
        server=MDNS_HOST,
    )


async def main() -> None:
    broker = Broker(CONFIG)
    await broker.start()
    zc = AsyncZeroconf(ip_version=IPVersion.V4Only)
    ips = local_ipv4()
    info = service_for(ips)
    await zc.async_register_service(info, allow_name_change=True)
    print(f"[broker] MQTT lokal aktif di port {PORT}, nama mDNS signcare-broker.local -> {ips}")
    print("[broker] dashboard: tab Koneksi -> Alamat Server 'localhost' -> Hubungkan. Ctrl+C untuk berhenti.")
    try:
        while True:  # laptop pindah Wi-Fi = IP berubah, umumkan ulang alamat yang baru
            await asyncio.sleep(10)
            now = local_ipv4()
            if now != ips:
                ips = now
                info = service_for(ips)
                try:  # perbarui, bukan daftar ulang (nama bentrok); gagal umumkan != broker mati
                    await zc.async_update_service(info)
                    print(f"[broker] alamat laptop berubah -> {ips}")
                except Exception as e:  # noqa: BLE001
                    print(f"[broker] gagal mengumumkan alamat baru ({e!r}), broker tetap jalan")
    finally:
        await zc.async_unregister_service(info)
        await zc.async_close()
        await broker.shutdown()


if __name__ == "__main__":
    import functools
    import builtins
    print = functools.partial(builtins.print, flush=True)  # noqa: A001  (log langsung tampil)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
