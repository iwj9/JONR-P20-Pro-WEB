/* Main Application Controller */
(() => {
  const { $, sleep, api, post, toast, SmartScheduler } = window.JONR_API;
  const scheduler = new SmartScheduler();
  let lastStatus = null;

  function syncSeg(id, val) {
    if (val == null) return;
    document.querySelectorAll(`#${id} button`).forEach((b) => {
      b.classList.toggle("active", +b.dataset.v === +val);
    });
  }

  function setModeAvailability(mode) {
    const mopOnly = +mode === 2;
    const sweepOnly = +mode === 1;
    $("fanSeg").classList.toggle("dimmed", mopOnly);
    $("waterSeg").classList.toggle("dimmed", sweepOnly);
    $("fanDim").textContent = mopOnly ? "물걸레만 모드에서는 미사용" : "";
    $("waterDim").textContent = sweepOnly ? "흡입만 모드에서는 미사용" : "";
  }

  function setCarpetVisibility(prefer) {
    const on = +prefer === 0;
    ["boostWrap", "twiceWrap", "firstWrap"].forEach((id) => {
      $(id).classList.toggle("hidden", !on);
    });
  }

  function renderAlerts(alerts) {
    const el = $("alertBanner");
    if (!alerts || !alerts.length) {
      el.classList.add("hidden");
      el.textContent = "";
      return;
    }
    el.textContent = alerts.map((a) => `⚠ ${a.text}`).join(" · ");
    el.classList.remove("hidden");
  }

  async function refreshStatus(syncConfig = false) {
    try {
      const s = await api(`/api/status${syncConfig ? "?sync=1" : ""}`);
      lastStatus = s;
      $("statArea").textContent = s.clean_area_m2 ?? 0;
      $("statTime").textContent = s.clean_time_min ?? 0;
      $("statBattery").textContent = s.battery ?? "–";
      $("stateBadge").textContent = s.status_name || "–";
      $("mainSub").textContent = `${s.status_name || "–"}${s.fw ? ` · FW ${s.fw}` : ""}`;

      const cleaning = !!s.has_active_task;
      $("startBtn").textContent = cleaning ? "❚❚ 일시정지" : "▶ 청소 시작";
      $("stopBtn").disabled = !cleaning;
      $("dockBtn").disabled = [9, 11, 13, 18].includes(s.status_code);

      syncSeg("modeSeg", s.mode);
      syncSeg("fanSeg", s.fan);
      syncSeg("waterSeg", s.water);
      syncSeg("countSeg", s.count);
      syncSeg("routeSeg", s.route);
      syncSeg("carpetSeg", s.carpet_prefer);
      setModeAvailability(s.mode);
      setCarpetVisibility(s.carpet_prefer);

      if (s.drying != null) $("optDrying").checked = !!s.drying;
      if (s.carpet_boost != null) $("optCarpetBoost").checked = !!s.carpet_boost;
      if (s.carpet_twice != null) $("optCarpetTwice").checked = !!s.carpet_twice;
      if (s.carpet_first != null) $("optCarpetFirst").checked = !!s.carpet_first;
      if (s.child_lock != null) $("optChildLock").checked = !!s.child_lock;
      if (s.mop_augment != null) $("optMopAugment").checked = !!s.mop_augment;
      if (s.break_clean != null) $("optBreakClean").checked = !!s.break_clean;
      if (s.disturb != null) {
        $("optDisturb").checked = !!s.disturb;
        $("disturbBox").classList.toggle("hidden", !s.disturb);
      }
      if (s.drying_time != null) syncSeg("dryTimeSeg", s.drying_time);
      if (s.mop_wash_freq != null) syncSeg("mopFreqSeg", s.mop_wash_freq);
      if (s.dust_collection != null) syncSeg("dustSeg", s.dust_collection);
      if (s.volume != null) { $("volRange").value = s.volume; $("volVal").textContent = s.volume; }
      if (s.language != null) $("langSel").value = String(s.language);
      if (s.disturb_time) {
        try {
          const d = typeof s.disturb_time === "string" ? JSON.parse(s.disturb_time) : s.disturb_time;
          $("dndStart").value = `${String(d.startHour).padStart(2, "0")}:${String(d.startMin).padStart(2, "0")}`;
          $("dndEnd").value = `${String(d.endHour).padStart(2, "0")}:${String(d.endMin).padStart(2, "0")}`;
          $("dndNoDust").checked = !!d.notDust;
          $("dndNoDry").checked = !!d.notDry;
        } catch (e) { /* ignore */ }
      }

      renderAlerts(s.alerts);
      scheduler.setMoving(s.is_moving);
      window.JONR_MAP.syncFromStatus(s);
    } catch (err) {
      $("mainSub").textContent = `연결 오류: ${err.message}`;
    }
  }

  /* ---------- Actions & Settings ---------- */
  async function sendAction(name) {
    try {
      await post("/api/action", { name });
      toast("명령 전송됨");
      setTimeout(() => refreshStatus(), 1200);
    } catch (err) {
      toast(`실패: ${err.message}`);
    }
  }

  $("startBtn").onclick = async () => {
    try {
      if (lastStatus?.has_active_task) {
        await sendAction("pause");
      } else {
        await window.JONR_MAP.startContextClean();
        setTimeout(() => refreshStatus(), 1200);
      }
    } catch (err) {
      toast(`실패: ${err.message}`);
    }
  };
  $("stopBtn").onclick = () => sendAction("stop");
  $("dockBtn").onclick = () => sendAction("dock");
  $("collectBtn").onclick = () => sendAction("collect");
  $("washBtn").onclick = () => sendAction("wash");
  $("dryBtn").onclick = () => sendAction("dry");
  $("locateBtn").onclick = () => sendAction("locate");

  [
    ["modeSeg", "mode"], ["fanSeg", "fan"], ["waterSeg", "water"],
    ["countSeg", "count"], ["routeSeg", "route"], ["carpetSeg", "carpet_prefer"],
    ["mopFreqSeg", "mop_freq"], ["dryTimeSeg", "drying_time"], ["dustSeg", "dust_collection"],
  ].forEach(([segId, key]) => {
    document.querySelectorAll(`#${segId} button`).forEach((b) => {
      b.onclick = async () => {
        syncSeg(segId, +b.dataset.v);
        if (segId === "modeSeg") setModeAvailability(+b.dataset.v);
        if (segId === "carpetSeg") setCarpetVisibility(+b.dataset.v);
        try {
          await post("/api/set", { key, value: +b.dataset.v });
          toast("설정 적용됨");
        } catch (err) {
          toast(`실패: ${err.message}`);
          refreshStatus();
        }
      };
    });
  });

  [
    ["optDrying", "drying"], ["optCarpetBoost", "carpet_boost"],
    ["optCarpetTwice", "carpet_twice"], ["optCarpetFirst", "carpet_first"],
    ["optChildLock", "child_lock"], ["optMopAugment", "mop_augment"],
    ["optBreakClean", "break_clean"],
  ].forEach(([id, key]) => {
    $(id).onchange = async (e) => {
      try {
        await post("/api/set", { key, value: e.target.checked });
        toast("저장됨");
      } catch (err) {
        toast(`실패: ${err.message}`);
        e.target.checked = !e.target.checked;
      }
    };
  });

  $("optDisturb").onchange = async (e) => {
    $("disturbBox").classList.toggle("hidden", !e.target.checked);
    try { await post("/api/set", { key: "disturb", value: e.target.checked }); }
    catch (err) { toast(`실패: ${err.message}`); }
  };

  $("dndSave").onclick = async () => {
    const [sh, sm] = $("dndStart").value.split(":").map(Number);
    const [eh, em] = $("dndEnd").value.split(":").map(Number);
    try {
      await post("/api/set", {
        key: "disturb_time",
        value: {
          startHour: sh, startMin: sm, endHour: eh, endMin: em,
          notDust: $("dndNoDust").checked ? 1 : 0,
          notDry: $("dndNoDry").checked ? 1 : 0,
        },
      });
      toast("청소금지 시간 저장됨");
    } catch (err) { toast(`실패: ${err.message}`); }
  };

  $("volRange").oninput = (e) => { $("volVal").textContent = e.target.value; };
  $("volRange").onchange = async (e) => {
    try { await post("/api/set", { key: "volume", value: +e.target.value }); toast("음량 저장됨"); }
    catch (err) { toast(`실패: ${err.message}`); }
  };
  $("langSel").onchange = async (e) => {
    try { await post("/api/set", { key: "language", value: +e.target.value }); toast("음성 언어 변경됨"); }
    catch (err) { toast(`실패: ${err.message}`); }
  };

  /* ---------- Maps ---------- */
  async function loadMaps() {
    try {
      const d = await api("/api/maps/list");
      const sel = $("mapSel");
      sel.innerHTML = "";
      (d.maps || []).forEach((m) => {
        const o = document.createElement("option");
        const active = d.current != null && String(m.mapId) === String(d.current);
        o.value = m.mapId;
        o.textContent = `${m.name || `지도 ${m.mapId}`}${active ? " (사용 중)" : ""}`;
        if (active) o.selected = true;
        if (m.temporary) o.disabled = true;
        sel.appendChild(o);
      });
    } catch (e) { /* ignore */ }
  }

  $("mapSwitchBtn").onclick = async () => {
    const mid = +$("mapSel").value;
    if (!Number.isFinite(mid)) return;
    toast("지도 전환 중…", 15000);
    try {
      await post("/api/maps/switch", { mapId: mid });
      await window.JONR_MAP.loadMap(true);
      await loadMaps();
      toast("지도 전환 완료");
    } catch (err) { toast(`전환 실패: ${err.message}`); }
  };

  $("refreshMapBtn").onclick = async () => {
    toast("지도 새로고침 중…");
    await window.JONR_MAP.loadMap(true);
    await loadMaps();
  };

  /* ---------- Drawers & Config ---------- */
  function openWin(id) {
    const w = $(id);
    if (!w) return;
    w.classList.remove("hidden");
    if (id === "winSettings") loadCfg();
    if (id === "winConsum") loadConsumables();
    requestAnimationFrame(() => {
      window.JONR_MAP.layoutMap();
      window.JONR_MAP.drawAll();
      w.scrollIntoView({ behavior: "smooth", inline: "end" });
    });
  }

  function closeWin(id) {
    const w = $(id);
    if (w) w.classList.add("hidden");
    requestAnimationFrame(() => {
      window.JONR_MAP.layoutMap();
      window.JONR_MAP.drawAll();
    });
  }

  $("cfgBtn").onclick = () => openWin("winSettings");
  document.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => closeWin(b.dataset.close); });
  document.querySelectorAll("[data-open]").forEach((b) => { b.onclick = () => openWin(b.dataset.open); });

  async function loadCfg() {
    try {
      const c = await api("/api/config");
      if (c.ip) $("cfgIp").value = c.ip;
      if (c.did) $("cfgDid").value = c.did;
      if (c.server) $("cfgServer").value = c.server;
      $("cfgToken").value = "";
      $("cfgToken").placeholder = c.has_token ? "저장됨 (변경 시에만 입력)" : "32자리 hex";
    } catch (e) { /* ignore */ }
  }

  $("cfgTokenEye").onclick = () => {
    const show = $("cfgToken").type === "password";
    $("cfgToken").type = show ? "text" : "password";
    $("cfgTokenEye").textContent = show ? "숨기기" : "보기";
  };

  $("cfgSave").onclick = async () => {
    $("cfgMsg").textContent = "연결 확인 중…";
    try {
      const r = await post("/api/config", {
        ip: $("cfgIp").value,
        token: $("cfgToken").value,
        did: $("cfgDid").value,
        server: $("cfgServer").value,
      });
      $("cfgMsg").textContent = `연결 성공 · ${r.info?.model || ""} (FW ${r.info?.fw || ""})`;
      $("cfgToken").value = "";
      refreshStatus(true);
    } catch (err) {
      $("cfgMsg").textContent = `실패: ${err.message}`;
    }
  };

  async function loadConsumables() {
    const box = $("consumList");
    box.innerHTML = '<span class="hint">불러오는 중…</span>';
    try {
      const d = await api("/api/consumables");
      const items = d.items || [];
      if (!items.length) { box.innerHTML = '<span class="hint">소모품 정보 없음</span>'; return; }
      box.innerHTML = items.map((it) => {
        const cls = it.remain <= 10 ? "dead" : (it.remain <= 30 ? "low" : "");
        return `<div class="item">
          <div class="item-top"><b>${it.label}</b><span>잔여 ${it.remain}%</span></div>
          <div class="cbar ${cls}"><i style="width:${it.remain}%"></i></div>
          <div class="item-actions"><button type="button" class="mini-btn" data-reset="${it.type}">수명 초기화</button></div>
        </div>`;
      }).join("");
      box.querySelectorAll("[data-reset]").forEach((b) => {
        b.onclick = async () => {
          if (!confirm("이 소모품의 수명을 초기화할까요?")) return;
          try {
            await post("/api/consumables/reset", { type: b.dataset.reset });
            toast("초기화 요청됨");
            await sleep(1200);
            loadConsumables();
          } catch (err) { toast(`실패: ${err.message}`); }
        };
      });
    } catch (err) {
      box.innerHTML = `<span class="hint">실패: ${err.message}</span>`;
    }
  }

  /* ---------- Theme & Orientation ---------- */
  function syncThemeSeg() {
    const cur = document.documentElement.dataset.theme || "system";
    document.querySelectorAll("#themeSeg button").forEach((b) => {
      b.classList.toggle("active", b.dataset.themeV === cur);
    });
  }
  document.querySelectorAll("#themeSeg button").forEach((b) => {
    b.onclick = () => {
      const t = b.dataset.themeV;
      document.documentElement.dataset.theme = t;
      try { localStorage.setItem("jonr.theme", t); } catch (e) { /* ignore */ }
      syncThemeSeg();
      window.JONR_MAP.drawAll();
    };
  });
  syncThemeSeg();

  function updateOrientation() {
    document.body.classList.toggle("portrait", window.innerWidth < window.innerHeight);
    window.JONR_MAP.layoutMap();
    window.JONR_MAP.drawAll();
  }
  window.addEventListener("resize", updateOrientation);

  /* ---------- Boot ---------- */
  (async () => {
    updateOrientation();
    await loadCfg();
    await refreshStatus(true);
    await window.JONR_MAP.loadMap(true);
    await loadMaps();
    scheduler.start(() => refreshStatus(false), () => window.JONR_MAP.refreshLive());
  })();
})();
