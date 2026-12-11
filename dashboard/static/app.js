(() => {
  const state = {
    audioEnabled: true,
    lastAlertedCallId: null,
    configLoaded: false,
    latestData: null,
  };

  const $ = (id) => document.getElementById(id);

  // Ikon SVG ringkas untuk status & metadata
  const ICONS = {
    check: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`,
    alert: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
    clock: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
    ruler: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1"><path d="M21 6H3v12h18V6z"/><path d="M7 6v4M11 6v3M15 6v4M19 6v3"/></svg>`,
    sun: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2"/></svg>`,
    bulb: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1"><path d="M9 18h6M10 22h4M15.09 14c.18-.98.65-1.74 1.41-2.5A4.65 4.65 0 0 0 18 8 6 6 0 0 0 6 8c0 1 .23 2.23 1.5 3.5.76.76 1.23 1.52 1.41 2.5"/></svg>`,
    shield: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>`,
    trend: `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>`,
  };

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add("hidden"), 3000);
  }

  function playAlertSound(priority) {
    if (!state.audioEnabled) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const seq =
        priority === "Tinggi"
          ? [[980, 0.18], [0, 0.08], [980, 0.18], [0, 0.08], [1180, 0.28]]
          : priority === "Sedang"
          ? [[720, 0.16], [0, 0.09], [860, 0.22]]
          : [[587, 0.18]];

      let t = ctx.currentTime + 0.02;
      for (const [freq, dur] of seq) {
        if (freq > 0) {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = priority === "Tinggi" ? "square" : "sine";
          osc.frequency.setValueAtTime(freq, t);
          gain.gain.setValueAtTime(0.14, t);
          gain.gain.exponentialRampToValueAtTime(0.001, t + dur);
          osc.connect(gain);
          gain.connect(ctx.destination);
          osc.start(t);
          osc.stop(t + dur);
        }
        t += dur;
      }
    } catch (_) {}
  }

  async function apiPost(url, payload = {}) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return res.json();
  }

  function setStatusPill(id, cls, icon, text) {
    const el = $(id);
    if (!el) return;
    el.className = `status-pill ${cls}`;
    el.innerHTML = `${icon}<span>${text}</span>`;
  }

  function renderMicroBars(containerId, values, activeCount, mode = "green") {
    const el = $(containerId);
    if (!el) return;
    const base = [38, 52, 44, 68, 58, 78, 48, 72, 86, 56, 42, 66, 76, 54];
    const bars = values && values.length ? values : base;
    el.innerHTML = bars
      .slice(-14)
      .map((h, i) => {
        const cls =
          mode === "warn" && i >= bars.length - 3
            ? "micro-bar warn"
            : i < activeCount
            ? `micro-bar ${mode}`
            : "micro-bar muted";
        return `<div class="${cls}" style="height:${Math.max(16, Math.min(100, h))}%"></div>`;
      })
      .join("");
  }

  function renderMicroWave(containerId, values, colorCls = "") {
    const el = $(containerId);
    if (!el) return;
    const base = [18, 26, 38, 50, 62, 70, 64, 52, 38, 26, 20, 18, 28, 46, 68, 86, 92, 72, 48, 32];
    const cols = values && values.length ? values : base;
    el.innerHTML = cols
      .slice(-20)
      .map((h) => `<div class="micro-wave-col ${colorCls}" style="height:${Math.max(12, Math.min(100, h))}%"></div>`)
      .join("");
  }

  function renderSegmentedBar(priorityCounts) {
    const biasa = priorityCounts.Biasa || 0;
    const sedang = priorityCounts.Sedang || 0;
    const tinggi = priorityCounts.Tinggi || 0;
    const total = biasa + sedang + tinggi;

    const pBiasa = total ? Math.round((biasa / total) * 100) : 0;
    const pSedang = total ? Math.round((sedang / total) * 100) : 0;
    const pTinggi = total ? Math.max(0, 100 - pBiasa - pSedang) : 0;

    $("distTotalLabel").textContent = `${total} panggilan`;
    $("segLabelBiasa").textContent = `Biasa ${pBiasa}%`;
    $("segLabelSedang").textContent = `Sedang ${pSedang}%`;
    $("segLabelTinggi").textContent = `Tolong ${pTinggi}%`;

    const segBiasa = $("segBiasa");
    const segSedang = $("segSedang");
    const segTinggi = $("segTinggi");

    segBiasa.style.width = `${total ? Math.max(12, pBiasa) : 60}%`;
    segSedang.style.width = `${total ? Math.max(10, pSedang) : 25}%`;
    segTinggi.style.width = `${total ? Math.max(10, pTinggi) : 15}%`;

    segBiasa.innerHTML = Array.from({ length: 14 }, () => `<span class="seg-tick"></span>`).join("");
    segTinggi.innerHTML = Array.from({ length: 5 }, () => `<span class="seg-block"></span>`).join("");
  }

  function renderBarList(containerId, countsMap) {
    const el = $(containerId);
    const entries = Object.entries(countsMap || {});
    if (!entries.length) {
      el.innerHTML = `<div class="empty-state small">Belum ada data log.</div>`;
      return;
    }
    const maxVal = Math.max(...entries.map(([, v]) => v), 1);
    el.innerHTML = entries
      .map(([name, val]) => {
        const pct = Math.round((val / maxVal) * 100);
        return `
          <div class="bar-row">
            <span>${name}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
            <strong>${val}</strong>
          </div>`;
      })
      .join("");
  }

  function populateConfigOnce(data) {
    if (state.configLoaded) return;
    state.configLoaded = true;

    $("simBedSelect").innerHTML = data.config.beds
      .map((b, i) => `<option value="${b}" ${i === 2 ? "selected" : ""}>${b}</option>`)
      .join("");

    $("simLabelSelect").innerHTML = data.config.actionable_labels
      .map((l) => `<option value="${l}">${data.config.label_display[l] || l}</option>`)
      .join("");

    $("mqttBrokerInput").value = data.mqtt.broker || "";
    $("mqttPortInput").value = data.mqtt.port || 1883;
    $("mqttPrefixInput").value = data.mqtt.topic_prefix || "signcare/bed";
  }

  function renderState(data) {
    state.latestData = data;
    populateConfigOnce(data);

    // Suara alert otomatis saat ada panggilan baru
    if (state.lastAlertedCallId === null) {
      state.lastAlertedCallId = data.latest_call_id;
    } else if (data.latest_call_id > state.lastAlertedCallId) {
      state.lastAlertedCallId = data.latest_call_id;
      if (data.active_calls.length > 0) {
        const newest = data.active_calls.reduce((a, b) => (a.id > b.id ? a : b));
        playAlertSound(newest.priority);
      }
    }

    const simMode = data.sim_mode;
    const mqttOn = data.mqtt.connected;

    $("modeBtnText").textContent = simMode ? "Uji Coba" : mqttOn ? "Live (alat asli)" : "Live (belum tersambung)";
    $("modeIcon").className = `pill-icon ${simMode ? "blue" : mqttOn ? "green" : "red"}`;
    $("modeChipText").textContent = simMode ? "Mode Uji Coba" : "Live (alat asli)";
    $("modeSubtext").textContent = simMode
      ? "Uji coba di komputer, tanpa alat ESP32"
      : mqttOn
      ? `Tersambung ke ${data.mqtt.broker}`
      : "Menunggu tersambung ke MQTT";

    $("quickSimPanel").classList.toggle("hidden", !simMode);

    $("mqttStatusBadge").textContent = mqttOn ? "Terhubung" : "Terputus";
    $("mqttStatusBadge").className = `status-pill ${mqttOn ? "green" : "amber"}`;
    $("mqttInfoText").textContent = mqttOn
      ? `Topik aktif: ${data.mqtt.topic_prefix}/+/call & status`
      : data.mqtt.last_error
      ? `Info: ${data.mqtt.last_error}`
      : "Belum tersambung ke MQTT.";

    // KPI Cards + Status Pill Modern
    $("kpiActive").textContent = data.kpis.active_count;
    if (data.kpis.active_count > 0) {
      setStatusPill("kpiActiveBadge", "amber", ICONS.clock, "Menunggu");
    } else {
      setStatusPill("kpiActiveBadge", "green", ICONS.check, "Aman");
    }

    $("kpiEmergency").textContent = data.kpis.darurat_aktif;
    if (data.kpis.darurat_aktif > 0) {
      setStatusPill("kpiEmergencyBadge", "red", ICONS.alert, "Mendesak");
    } else {
      setStatusPill("kpiEmergencyBadge", "green", ICONS.shield, "Aman");
    }

    $("kpiOnline").textContent = `${data.kpis.online_beds}/${data.kpis.total_beds}`;
    const allOnline = data.kpis.total_beds > 0 && data.kpis.online_beds === data.kpis.total_beds;
    if (data.kpis.total_beds === 0) {
      setStatusPill("kpiOnlineBadge", "neutral", ICONS.clock, "Menunggu alat");
    } else if (allOnline) {
      setStatusPill("kpiOnlineBadge", "green", ICONS.check, "Normal");
    } else {
      setStatusPill("kpiOnlineBadge", "amber", ICONS.alert, "Ada yang putus");
    }

    $("kpiTotalShift").textContent = data.kpis.total_calls;
    setStatusPill("avgConfidenceBadge", "green", ICONS.trend, `${data.kpis.avg_confidence}%`);

    // Micro Charts dari data aktual (dengan baseline rapi jika kosong)
    const series = data.charts.recent_series || [];
    const confBars = series.map((s) => Math.round((s.confidence || 0.8) * 100));
    renderMicroBars("microBarsActive", confBars, Math.max(4, data.kpis.active_count * 2), data.kpis.active_count > 0 ? "amber" : "green");
    renderMicroWave("microWaveEmergency", confBars, data.kpis.darurat_aktif > 0 ? "alert" : "");
    renderMicroBars(
      "microBarsBeds",
      null,
      data.kpis.total_beds ? Math.round((data.kpis.online_beds / data.kpis.total_beds) * 14) : 10,
      "green"
    );
    renderMicroWave("microWaveShift", confBars, "blue");

    renderSegmentedBar(data.charts.priority_counts);

    // Banner Darurat
    const banner = $("emergencyBanner");
    if (data.kpis.darurat_aktif > 0) {
      const urgentBeds = [
        ...new Set(data.active_calls.filter((c) => c.priority === "Tinggi").map((c) => c.bed_id)),
      ].join(", ");
      $("emergencyBedsText").textContent = urgentBeds;
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }

    // Antrean Panggilan
    const callsList = $("activeCallsList");
    if (!data.active_calls.length) {
      callsList.innerHTML = `<div class="empty-state">Belum ada panggilan yang menunggu.</div>`;
    } else {
      callsList.innerHTML = data.active_calls
        .map((c) => {
          const disp = data.config.label_display[c.label] || c.label;
          const badgeCls =
            c.priority === "Tinggi" ? "red" : c.priority === "Sedang" ? "amber" : "green";
          const btnCls = c.priority === "Tinggi" ? "urgent" : "dark";
          const dist = c.distance_cm != null ? `${Number(c.distance_cm).toFixed(1)} cm` : "-";
          const ldr = c.ldr_raw != null ? c.ldr_raw : "-";
          const led = c.led_assist ? "ON" : "OFF";
          const jam = String(c.received_at || "").slice(11, 19);
          const conf = c.confidence != null ? `${Math.round(c.confidence * 100)}%` : "-";
          return `
            <div class="call-item prio-${c.priority}">
              <div>
                <div class="call-title-row">
                  <strong>${c.bed_id} — ${disp}</strong>
                  <span class="status-pill ${badgeCls}">${c.priority}</span>
                </div>
                <div class="meta-chips">
                  <span class="meta-chip">${ICONS.clock} ${jam}</span>
                  <span class="meta-chip">${ICONS.trend} ${conf}</span>
                  <span class="meta-chip">${ICONS.ruler} ${dist}</span>
                  <span class="meta-chip">${ICONS.sun} LDR ${ldr}</span>
                  <span class="meta-chip">${ICONS.bulb} LED ${led}</span>
                </div>
              </div>
              <button class="pill-btn ${btnCls} ack-btn" data-bed="${c.bed_id}" data-id="${c.id}" type="button">
                Menuju
              </button>
            </div>`;
        })
        .join("");

      callsList.querySelectorAll(".ack-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const res = await apiPost("/api/ack", {
            bed_id: btn.dataset.bed,
            call_id: Number(btn.dataset.id),
          });
          showToast(res.message || "Balasan sudah dikirim.");
          fetchState();
        });
      });
    }

    // OLED Preview
    if (data.last_oled_preview) {
      $("oledPreviewBox").classList.remove("hidden");
      $("oledPreviewText").textContent = data.last_oled_preview;
    } else {
      $("oledPreviewBox").classList.add("hidden");
    }

    // Status Kasur (pakai icon-chips, tanpa titik pemisah)
    $("liveCountLabel").textContent = `${data.bed_statuses.length} kasur`;
    const bedList = $("bedStatusList");
    if (!data.bed_statuses.length) {
      bedList.innerHTML = `<div class="empty-state small">Belum ada status kasur.</div>`;
    } else {
      bedList.innerHTML = data.bed_statuses
        .map((b) => {
          const isOn = Boolean(b.online);
          const dist = b.distance_cm != null ? `${Number(b.distance_cm).toFixed(1)} cm` : "-";
          const ldr = b.ldr_raw != null ? b.ldr_raw : "-";
          const led = b.led_assist ? "ON" : "OFF";
          const seen = String(b.last_seen || "").slice(11, 19);
          return `
            <div class="bed-row">
              <div class="bed-row-top">
                <strong>${b.bed_id}</strong>
                <span class="status-pill ${isOn ? "green" : "red"}">
                  ${isOn ? ICONS.check : ICONS.alert}
                  <span>${isOn ? "Online" : "Terputus"}</span>
                </span>
              </div>
              <div class="meta-chips">
                <span class="meta-chip">${ICONS.ruler} ${dist}</span>
                <span class="meta-chip">${ICONS.sun} ${ldr}</span>
                <span class="meta-chip">${ICONS.bulb} ${led}</span>
                <span class="meta-chip">${ICONS.clock} ${seen}</span>
              </div>
              ${
                isOn
                  ? ""
                  : `<div class="bed-offline-alert">OLED: KONEKSI TERPUTUS — TEKAN BEL RS</div>`
              }
            </div>`;
        })
        .join("");
    }

    // Riwayat
    renderBarList("chartByLabel", data.charts.label_counts);
    renderBarList("chartByBed", data.charts.bed_counts);

    const tbody = $("historyTableBody");
    if (!data.history.length) {
      tbody.innerHTML = `<tr><td colspan="10" class="muted">Belum ada catatan panggilan di shift ini.</td></tr>`;
    } else {
      tbody.innerHTML = data.history
        .map((r) => {
          const jam = String(r.received_at || "").replace("T", " ").slice(0, 19);
          const conf = r.confidence != null ? `${Math.round(r.confidence * 100)}%` : "-";
          const dist = r.distance_cm != null ? `${Number(r.distance_cm).toFixed(1)}` : "-";
          return `
            <tr>
              <td>${jam}</td>
              <td><strong>${r.bed_id}</strong></td>
              <td>${r.label}</td>
              <td>${r.priority}</td>
              <td>${conf}</td>
              <td>${dist}</td>
              <td>${r.ldr_raw ?? "-"}</td>
              <td>${r.led_assist ? "ON" : "OFF"}</td>
              <td>${r.status}</td>
              <td>${r.source || "-"}</td>
            </tr>`;
        })
        .join("");
    }
  }

  async function fetchState() {
    try {
      const res = await fetch("/api/state");
      const data = await res.json();
      renderState(data);
    } catch (_) {}
  }

  // Navigasi Tab
  document.querySelectorAll(".nav-pill[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-pill[data-tab]").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });

  $("audioToggleBtn").addEventListener("click", () => {
    state.audioEnabled = !state.audioEnabled;
    $("audioLabel").textContent = state.audioEnabled ? "Suara Aktif" : "Suara Mati";
    $("audioIcon").className = `pill-icon ${state.audioEnabled ? "green" : "gray"}`;
  });

  $("refreshBtn").addEventListener("click", () => {
    fetchState();
    showToast("Data sudah diperbarui.");
  });

  $("modeToggleBtn").addEventListener("click", async () => {
    const next = !(state.latestData?.sim_mode ?? true);
    await apiPost("/api/mode", { sim_mode: next });
    fetchState();
    showToast(next ? "Mode Uji Coba aktif." : "Mode Live (alat asli) aktif.");
  });

  $("testSoundBtn").addEventListener("click", () => {
    playAlertSound("Sedang");
  });

  $("sendSimCallBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/simulate/call", {
      bed_id: $("simBedSelect").value,
      label: $("simLabelSelect").value,
      dark_room: $("simDarkCheck").checked,
    });
    showToast(res.message);
    fetchState();
  });

  $("setOnlineBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/simulate/status", {
      bed_id: $("simBedSelect").value,
      online: true,
      dark_room: $("simDarkCheck").checked,
    });
    showToast(res.message);
    fetchState();
  });

  $("setOfflineBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/simulate/status", {
      bed_id: $("simBedSelect").value,
      online: false,
      dark_room: $("simDarkCheck").checked,
    });
    showToast(res.message);
    fetchState();
  });

  $("seedDemoBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/simulate/seed");
    showToast(res.message);
    fetchState();
  });

  $("resetLogBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/reset");
    state.lastAlertedCallId = 0;
    showToast(res.message);
    fetchState();
  });

  $("mqttConnectBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/mqtt/connect", {
      broker: $("mqttBrokerInput").value,
      port: Number($("mqttPortInput").value),
      topic_prefix: $("mqttPrefixInput").value,
    });
    showToast(res.message);
    fetchState();
  });

  $("mqttDisconnectBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/mqtt/disconnect");
    showToast(res.message);
    fetchState();
  });

  $("genSummaryBtn").addEventListener("click", async () => {
    $("llmOutputBox").textContent = "Sedang menyusun rangkuman shift...";
    const res = await apiPost("/api/llm/summary", {
      provider: "gemini",
      question: $("llmQuestionInput").value,
    });
    $("llmOutputBox").textContent = res.summary;
    if (res.exec_mode) {
      const m = res.exec_mode.match(/^Gemini \((.+)\)$/);
      if (m) {
        const prettyModel = m[1]
          .split("-")
          .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
          .join(" ");
        $("llmProviderNote").textContent = `Provided by ${prettyModel}`;
      } else {
        $("llmProviderNote").textContent = `Provided by ${res.exec_mode}`;
      }
    }
  });

  let tgPollTimer = null;

  async function loadTelegram() {
    const res = await fetch("/api/telegram").then((r) => r.json());
    const ready = res.enabled && res.has_token && res.chat_id;
    $("tgStatusBadge").textContent = ready ? "Tersambung" : "Belum tersambung";
    $("tgStatusBadge").className = `status-pill ${ready ? "green" : "amber"}`;
    $("tgConnectBtn").textContent = ready ? "Hubungkan Ulang" : "Hubungkan ke Telegram";
  }

  $("tgConnectBtn").addEventListener("click", async () => {
    clearInterval(tgPollTimer);
    const link = await apiPost("/api/telegram/link", {});
    if (!link.ok) {
      showToast(link.message);
      return;
    }
    window.open(link.url, "_blank");
    $("tgHelpText").textContent = "Menunggu kamu menekan Start di Telegram...";
    let tries = 0;
    tgPollTimer = setInterval(async () => {
      tries += 1;
      const res = await apiPost("/api/telegram/confirm", { after_update_id: link.after_update_id });
      if (res.ok) {
        clearInterval(tgPollTimer);
        $("tgHelpText").textContent = "Telegram sudah tersambung. Cek chat bot untuk pesan konfirmasi.";
        showToast(res.message);
        loadTelegram();
      } else if (tries >= 40) {
        clearInterval(tgPollTimer);
        $("tgHelpText").textContent = "Belum ada Start yang diterima. Klik tombol lagi untuk mencoba ulang.";
      }
    }, 3000);
  });

  $("tgOffBtn").addEventListener("click", async () => {
    clearInterval(tgPollTimer);
    const res = await apiPost("/api/telegram/save", { enabled: false });
    showToast("Notifikasi Telegram dimatikan.");
    loadTelegram();
  });

  $("tgTestBtn").addEventListener("click", async () => {
    const res = await apiPost("/api/telegram/test");
    showToast(res.message);
  });

  loadTelegram();
  fetchState();
  setInterval(fetchState, 2000);
})();
