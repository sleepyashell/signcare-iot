"""SignCare - UI pemantau perangkat ESP32 DevKit (firmware env hw_check_devkit).

Membaca Serial Monitor DevKit, lalu menampilkan status tiap komponen di browser:
ESP32-CAM (UART), HC-SR04, LDR, OLED, dan LED.

Jalankan (pakai Python PlatformIO yang sudah punya pyserial):
    C:\\Users\\<user>\\.platformio\\penv\\Scripts\\python.exe firmware_cam/tools/hw_monitor.py
    (opsional: --port COM5  --http 8765)
Lalu buka http://localhost:8765

Tutup Serial Monitor PlatformIO dulu, karena port COM hanya bisa dibuka satu program.
"""

import argparse
import json
import re
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import serial
from serial.tools import list_ports

STATE = {"data": None, "t": 0.0, "port": None, "serial": "mencari port...", "log": deque(maxlen=12), "cam_url": None}
LOCK = threading.Lock()
SER = {"port": None}  # port serial aktif, dipakai /cmd untuk mengirim perintah ke DevKit


def pick_port(wanted):
    if wanted:
        return wanted
    for p in list_ports.comports():
        desc = f"{p.description} {p.manufacturer or ''}".lower()
        if any(k in desc for k in ("usb serial", "ch340", "cp210", "ftdi", "uart")):
            return p.device
    return None


def serial_loop(wanted, baud):
    while True:
        port = pick_port(wanted)
        if not port:
            with LOCK:
                STATE["serial"] = "port DevKit tidak ditemukan (cek kabel USB)"
            time.sleep(2)
            continue
        try:
            ser = serial.Serial()
            ser.port, ser.baudrate, ser.timeout = port, baud, 1
            ser.dtr = ser.rts = False  # jangan reset DevKit saat port dibuka
            ser.open()
            SER["port"] = ser
            with LOCK:
                STATE["port"], STATE["serial"] = port, "terhubung"
            pending = b""
            while True:
                raw = ser.readline()
                if not raw:
                    continue
                if not raw.endswith(b"\n"):  # readline kena timeout di tengah baris: sambung nanti
                    pending += raw
                    continue
                raw, pending = pending + raw, b""
                line = raw.decode("utf-8", "replace").strip()
                if "@{" in line and not line.startswith("@{"):
                    line = line[line.index("@{"):]
                if line.startswith("@{"):
                    try:
                        d = json.loads(line[1:])
                    except json.JSONDecodeError:
                        continue
                    with LOCK:
                        STATE["data"], STATE["t"] = d, time.time()
                elif m := re.search(r"pratinjau: (http://[\w.:-]+)", line):
                    with LOCK:
                        STATE["cam_url"] = m.group(1)
                elif line.endswith("}") and '"' in line and not line.startswith("["):
                    continue  # potongan baris @{json} yang terbelah, bukan log
                elif line and sum(c.isprintable() for c in line) / len(line) > 0.9:
                    # baris acak (noise saat DevKit boot/reset) dibuang
                    with LOCK:
                        STATE["log"].append(line[:200])
        except serial.SerialException as e:
            with LOCK:
                STATE["serial"] = f"{port}: {e}"
            time.sleep(2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype):
        b = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        # /cmd  body JSON {"lines": [...]}: diteruskan baris demi baris ke Serial DevKit.
        # Isinya (misal password Wi-Fi) tidak dicatat di log mana pun.
        if self.path != "/cmd":
            self.send_error(404)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            lines = json.loads(self.rfile.read(n))["lines"]
            ser = SER["port"]
            if not ser or not ser.is_open:
                raise RuntimeError("DevKit belum terhubung")
            for ln in lines:
                ser.write((str(ln).replace("\n", " ") + "\n").encode("utf-8"))
                ser.flush()
                time.sleep(0.3)
            self._send('{"ok":true}', "application/json")
        except Exception as e:  # noqa: BLE001
            self._send(json.dumps({"ok": False, "err": str(e)}), "application/json")

    def do_GET(self):
        if self.path.startswith("/state"):
            with LOCK:
                s = {
                    "data": STATE["data"],
                    "age": time.time() - STATE["t"] if STATE["t"] else None,
                    "port": STATE["port"],
                    "serial": STATE["serial"],
                    "log": list(STATE["log"]),
                    "cam_url": STATE["cam_url"],
                }
            self._send(json.dumps(s), "application/json")
        else:
            self._send(PAGE, "text/html; charset=utf-8")


PAGE = r"""<!DOCTYPE html>
<html lang="id"><head><meta charset="utf-8"><title>SignCare - Pemantau Perangkat</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2430;--mute:#667085;--line:#e4e7ec;
--ok:#12805c;--okbg:#e6f4ee;--warn:#a15c00;--warnbg:#fdf1de;--bad:#b42318;--badbg:#fdeceb}
@media (prefers-color-scheme:dark){:root{--bg:#111418;--card:#1a1f26;--fg:#e7eaee;--mute:#98a2b3;
--line:#2b323c;--ok:#4cc38a;--okbg:#14301f;--warn:#f0b35a;--warnbg:#3a2a12;--bad:#f97066;--badbg:#3b1715}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}
header{padding:20px 24px 8px}h1{font-size:20px;margin:0}#conn{color:var(--mute);margin-top:4px}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;padding:12px 24px 24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.top{display:flex;justify-content:space-between;align-items:center;gap:8px}
.name{font-weight:600}.pin{color:var(--mute);font-size:13px}
.chip{font-size:12px;font-weight:600;padding:2px 9px;border-radius:99px;white-space:nowrap}
.ok{color:var(--ok);background:var(--okbg)}.warn{color:var(--warn);background:var(--warnbg)}.bad{color:var(--bad);background:var(--badbg)}
.big{font-size:28px;font-weight:650;margin:10px 0 2px;font-variant-numeric:tabular-nums}
.sub{color:var(--mute);font-size:13px;font-variant-numeric:tabular-nums}
.bar{height:8px;background:var(--line);border-radius:4px;margin-top:10px;overflow:hidden}
.bar>i{display:block;height:100%;background:var(--fg);opacity:.55}
.leds{display:flex;gap:14px;margin-top:12px}.led{text-align:center;font-size:12px;color:var(--mute)}
.dot{width:22px;height:22px;border-radius:50%;margin:0 auto 4px;border:2px solid var(--line);background:transparent}
.dot.on{background:#f5b301;border-color:#f5b301}
#log,#camcard,#nodecard{grid-column:1/-1}input{padding:5px 8px;border-radius:6px;border:1px solid var(--line);background:transparent;color:inherit}#camframe{width:100%;height:1150px;border:1px solid var(--line);border-radius:8px;margin:10px 0 6px;background:#111}pre{margin:8px 0 0;font:12px/1.5 ui-monospace,Consolas,monospace;color:var(--mute);white-space:pre-wrap}
</style></head><body>
<header><h1>SignCare - Pemantau Perangkat DevKit</h1><div id="conn">memuat...</div></header>
<main>
 <div class="card"><div class="top"><div><div class="name">ESP32 DevKit</div><div class="pin">USB Serial</div></div><span id="c_dev" class="chip">-</span></div>
  <div class="big" id="v_dev">-</div><div class="sub" id="s_dev"></div></div>
 <div class="card"><div class="top"><div><div class="name">ESP32-CAM (UART)</div><div class="pin">U0T &rarr; GPIO 16</div></div><span id="c_cam" class="chip">-</span></div>
  <div class="big" id="v_cam">-</div><div class="sub" id="s_cam"></div></div>
 <div class="card"><div class="top"><div><div class="name">HC-SR04</div><div class="pin">TRIG 18 / ECHO 19</div></div><span id="c_hc" class="chip">-</span></div>
  <div class="big" id="v_hc">-</div><div class="sub" id="s_hc"></div><div class="bar"><i id="b_hc"></i></div></div>
 <div class="card"><div class="top"><div><div class="name">LDR</div><div class="pin">AO &rarr; GPIO 34</div></div><span id="c_ldr" class="chip">-</span></div>
  <div class="big" id="v_ldr">-</div><div class="sub" id="s_ldr"></div><div class="bar"><i id="b_ldr"></i></div></div>
 <div class="card"><div class="top"><div><div class="name">OLED 0,96"</div><div class="pin">SDA 21 / SCL 22</div></div><span id="c_oled" class="chip">-</span></div>
  <div class="big" id="v_oled">-</div><div class="sub" id="s_oled"></div></div>
 <div class="card"><div class="top"><div><div class="name">LED</div><div class="pin">GPIO 26 / 27 / 32</div></div><span class="chip warn">cek dengan mata</span></div>
  <div class="leds"><div class="led"><div class="dot" id="l26"></div>26 indikator</div><div class="led"><div class="dot" id="l27"></div>27 indikator</div><div class="led"><div class="dot" id="l32"></div>32 redup hangat</div></div>
  <div class="sub" style="margin-top:10px">Lingkaran kuning = LED yang seharusnya sedang menyala.</div></div>
 <div class="card" id="camcard"><div class="top"><div><div class="name">Pratinjau kamera + setelan</div>
  <div class="pin" id="camurl">menunggu alamat dari ESP32-CAM (dikirim tiap 10 detik)...</div></div>
  <a id="camopen" class="chip ok" target="_blank" style="display:none;text-decoration:none">buka di tab baru</a></div>
  <iframe id="camframe" title="ESP32-CAM"></iframe>
  <div class="sub">Laptop harus satu jaringan dengan ESP32-CAM: Wi-Fi rumah yang sama, atau tersambung ke hotspot SignCare-CAM.</div></div>
 <div class="card" id="nodecard"><div class="top"><div><div class="name">Node kasur (MQTT ke dashboard)</div>
  <div class="pin">topik signcare/bed/&lt;kasur&gt;/call (broker: lihat Info)</div></div><span class="chip" id="c_node">-</span></div>
  <div class="big" id="v_node">-</div><div class="sub" id="s_node">firmware devkit (src/main.cpp) belum terpasang?</div>
  <details style="margin-top:8px"><summary>Atur Wi-Fi / nomor kasur DevKit</summary>
  <p><input id="w_ssid" placeholder="Nama Wi-Fi (SSID)"> <input id="w_pass" type="password" placeholder="Password Wi-Fi">
  <button onclick="cmd(['wifi',$('w_ssid').value,$('w_pass').value]);$('w_pass').value=''">Simpan Wi-Fi</button></p>
  <p><button onclick="cmd(['wifi kamera'])">Pakai hotspot kamera (tanpa internet, broker di laptop)</button>
  <button onclick="cmd(['broker broker.hivemq.com'])">Pakai broker internet (HiveMQ)</button></p>
  <p><input id="w_bed" placeholder="Kasur-1"> <button onclick="cmd(['kasur '+$('w_bed').value])">Simpan nomor kasur</button>
  <button onclick="cmd(['info'])">Info</button></p>
  <div class="sub" id="s_cmd">Disimpan di memori DevKit, lalu DevKit restart. Password tidak ditampilkan di log.</div></details></div>
 <div class="card" id="log"><div class="name">Log Serial terakhir</div><pre id="v_log"></pre></div>
</main>
<script>
const $=id=>document.getElementById(id);const H=[];
async function cmd(lines){$("s_cmd").textContent="mengirim...";try{const r=await (await fetch("/cmd",{method:"POST",body:JSON.stringify({lines})})).json();
 $("s_cmd").textContent=r.ok?"terkirim, lihat log di bawah":"gagal: "+r.err}catch(e){$("s_cmd").textContent="gagal: "+e}}
function chip(id,cls,txt){const e=$(id);e.className="chip "+cls;e.textContent=txt}
async function tick(){
 let s;try{s=await (await fetch("/state")).json()}catch(e){$("conn").textContent="Server monitor mati. Jalankan lagi hw_monitor.py";return}
 const d=s.data, fresh=d&&s.age!==null&&s.age<2.5;
 $("conn").textContent=(s.port?s.port+" - ":"")+s.serial+(d?` - data ${s.age.toFixed(1)} dtk lalu`:"");
 $("v_log").textContent=s.log.join("\n");
 if(d&&d.state!==undefined){const ok=d.wifi&&d.mqtt;chip("c_node",ok?"ok":"bad",ok?"online":d.wifi?"mqtt putus":"wi-fi putus");
  const nm={idle:"Siap",hold:"Hold-to-Confirm "+d.label,terkirim:"Panggilan terkirim",menuju:"Perawat sedang menuju"};
  $("v_node").textContent=nm[d.state]||d.state;$("s_node").textContent=`${d.bed} | gate HC-SR04 ${d.dist>=20&&d.dist<=70?"masuk":"di luar"} | LED hangat ${d.dark?"nyala (gelap)":"mati (terang)"}`}
 if(s.cam_url&&$("camframe").dataset.u!==s.cam_url){$("camframe").dataset.u=s.cam_url;$("camframe").src=s.cam_url;
  $("camurl").textContent=s.cam_url;$("camopen").href=s.cam_url;$("camopen").style.display=""}
 if(!d){chip("c_dev","bad","belum ada data");$("s_dev").textContent="Pastikan DevKit berisi firmware hw_check_devkit";return}
 chip("c_dev",fresh?"ok":"bad",fresh?"online":"tidak merespons");
 $("v_dev").textContent=`${Math.floor(d.up/60)}m ${d.up%60}d`;$("s_dev").textContent="waktu nyala sejak reset";
 // model asli ~1 label/detik: hitung laju dari perubahan total selama ~4 detik terakhir
 const now=Date.now();H.push([now,d.uart_total]);while(H.length>1&&now-H[0][0]>4000)H.shift();
 const span=(now-H[0][0])/1000, rate=span>0.5?(d.uart_total-H[0][1])/span:d.uart_rate;
 const camOk=fresh&&rate>0;
 chip("c_cam",camOk?(d.uart_bad?"warn":"ok"):"bad",camOk?(d.uart_bad?"ada data rusak":"menerima"):"tidak ada data");
 $("v_cam").textContent=d.label==="-"?"-":`${d.label} ${d.conf.toFixed(2)}`;
 $("s_cam").textContent=`${rate.toFixed(1)} label/dtk - total ${d.uart_total} - rusak ${d.uart_bad}`;
 if(d.dist<0){chip("c_hc","bad","tidak ada echo");$("v_hc").textContent="-";$("s_hc").textContent="cek kabel & pembagi tegangan ECHO";$("b_hc").style.width="0"}
 else{const gate=d.dist>=20&&d.dist<=70;chip("c_hc","ok","membaca");$("v_hc").textContent=d.dist.toFixed(0)+" cm";
  $("s_hc").textContent=gate?"di area gate 20-70 cm (pasien terdeteksi)":"di luar gate 20-70 cm";$("b_hc").style.width=Math.min(100,d.dist/2)+"%"}
 const flat=d.ldr_min===d.ldr_max, rail=d.ldr>=4095||d.ldr<=0;
 chip("c_ldr",flat||rail?"warn":"ok",flat?"tidak berubah":rail?"mentok":"merespons");
 $("v_ldr").textContent=d.ldr;$("s_ldr").textContent=`min ${d.ldr_min} - maks ${d.ldr_max}`+(flat?" - tutup/senter LDR untuk menguji":"");
 $("b_ldr").style.width=(d.ldr/4095*100)+"%";
 chip("c_oled",d.oled?"ok":"bad",d.oled?"terhubung":"tidak terdeteksi");
 $("v_oled").textContent=d.oled?"0x3C":"-";$("s_oled").textContent=`${d.i2c} perangkat I2C ditemukan saat boot`;
 for(const p of [26,27,32])$("l"+p).className="dot"+(fresh&&d.led===p?" on":"");
}
tick();setInterval(tick,500);
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser(description="UI pemantau perangkat SignCare DevKit")
    ap.add_argument("--port", help="port COM DevKit, mis. COM5 (default: cari otomatis)")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--http", type=int, default=8765)
    a = ap.parse_args()
    threading.Thread(target=serial_loop, args=(a.port, a.baud), daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", a.http), Handler)
    print(f"Pemantau jalan: buka http://localhost:{a.http}  (Ctrl+C untuk berhenti)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
