/* Interactive Map Canvas Editor: Viewport HiDPI Canvas + Zoom-Proportional Icons + Crisp DOM Labels */
(() => {
  const { $, api, post, toast } = window.JONR_API;

  const mapImg = $("mapImg");
  const mapCv = $("mapCanvas");
  const mapWrap = $("mapWrap");
  const mapInner = $("mapInner");
  const mapLabels = $("mapLabels");

  const HIT_PX = 12;
  const ZOOM_MIN = 0.6;
  const ZOOM_MAX = 3.2;

  const KINDS = {
    thres: {
      label: "문턱",
      color: "#ff8c00",
      types: [
        { v: 2, l: "문지방", shape: "doorsill" },
        { v: 1, l: "미닫이 문턱", shape: "doorsill" },
      ],
    },
    virtual: {
      label: "가상벽",
      color: "#e33725",
      types: [
        { v: 1, l: "가상벽 (선)", shape: "line" },
        { v: 2, l: "금지구역 (사각형)", shape: "rect" },
      ],
    },
    mop: {
      label: "물걸레 금지",
      color: "#ffab47",
      types: [{ v: 2, l: "물걸레 금지", shape: "rect" }],
    },
    carpet: {
      label: "카펫",
      color: "#2cd5ae",
      types: [{ v: 1, l: "카펫", shape: "rect" }],
    },
  };

  const CARPET_STRAT = ["적응", "회피", "통과", "무시"];
  const KIND_ORDER = ["virtualWalls", "mopWalls", "carpet", "thres"];
  const KEY_TO_KIND = { virtualWalls: "virtual", mopWalls: "mop", carpet: "carpet", thres: "thres" };

  const state = {
    meta: null,
    walls: null,
    rooms: [],
    dock: null,
    tool: "full",
    kind: "thres",
    selectedRooms: [],
    zones: [],
    elems: [],
    original: [],
    live: { pos: null, trace: [] },
    draft: null,
    drag: null,
    pan: null,
    panX: 0,
    panY: 0,
    zoom: 1,
    seq: 1,
    cleaningLock: false,
    zoneTask: false,
    lastCleanTool: null,
    expandedCarpets: new Set(),
  };

  const clone = (o) => JSON.parse(JSON.stringify(o));
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

  /* ---------- Map <-> Screen Coordinate Transforms ---------- */
  function mapTransform() {
    const natW = mapImg.naturalWidth || state.meta?.img_w || 0;
    const natH = mapImg.naturalHeight || state.meta?.img_h || 0;
    if (!natW || !natH) return null;
    const wrapRect = mapWrap.getBoundingClientRect();
    const imgRect = mapImg.getBoundingClientRect();
    if (!wrapRect.width || !wrapRect.height || !imgRect.width || !imgRect.height) return null;
    return {
      ox: imgRect.left - wrapRect.left,
      oy: imgRect.top - wrapRect.top,
      sx: imgRect.width / natW,
      sy: imgRect.height / natH,
      wrapW: wrapRect.width,
      wrapH: wrapRect.height,
    };
  }

  function mapToScreen(px, py, t) {
    return [t.ox + px * t.sx, t.oy + py * t.sy];
  }

  function screenToMap(cx, cy, t) {
    return [(cx - t.ox) / t.sx, (cy - t.oy) / t.sy];
  }

  function evtPos(e) {
    const t = mapTransform();
    const wrapRect = mapWrap.getBoundingClientRect();
    const cx = e.clientX - wrapRect.left;
    const cy = e.clientY - wrapRect.top;
    return t ? screenToMap(cx, cy, t) : [cx, cy];
  }

  function pxToScene(px, py) {
    const k = state.meta.scale, ox = state.meta.ox || 0, oy = state.meta.oy || 0;
    const col = (px - ox - k / 2) / k;
    const row = (py - oy - k / 2) / k;
    return [
      Math.round(col + state.meta.y_max),
      Math.round(800 - state.meta.x_min - (state.meta.height - 1) + row),
    ];
  }

  function sceneToPx(sx, sy) {
    const k = state.meta.scale, ox = state.meta.ox || 0, oy = state.meta.oy || 0;
    const col = sx - state.meta.y_max;
    const row = (state.meta.height - 1) - ((800 - sy) - state.meta.x_min);
    return [col * k + k / 2 + ox, row * k + k / 2 + oy];
  }

  function doorsillHeightUnits(dtype) {
    const res = state.meta?.resolution || 5;
    const cm = +dtype === 1 ? 10 : 20;
    return Math.max(1, Math.round(cm / res));
  }

  function doorsillQuadPx(aPx, bPx, dtype) {
    const k = state.meta?.scale || 4;
    const hPx = doorsillHeightUnits(dtype) * k;
    const angle = Math.atan2(bPx[1] - aPx[1], bPx[0] - aPx[0]);
    const ox = -hPx * Math.sin(angle);
    const oy = hPx * Math.cos(angle);
    return [
      [aPx[0], aPx[1]],
      [bPx[0], bPx[1]],
      [bPx[0] + ox, bPx[1] + oy],
      [aPx[0] + ox, aPx[1] + oy],
    ];
  }

  function segDist(p, a, b) {
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const l2 = dx * dx + dy * dy || 1;
    let t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2;
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
  }

  function pointInPoly(p, poly) {
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const xi = poly[i][0], yi = poly[i][1];
      const xj = poly[j][0], yj = poly[j][1];
      const intersect = ((yi > p[1]) !== (yj > p[1])) &&
        (p[0] < ((xj - xi) * (p[1] - yi)) / ((yj - yi) || 1e-9) + xi);
      if (intersect) inside = !inside;
    }
    return inside;
  }

  function metersPerUnit() {
    return (state.meta?.resolution || 5) / 100;
  }

  function fmtMeters(v) {
    const n = Math.round(v * 10) / 10;
    return `${Math.abs(n - Math.round(n)) < 0.05 ? Math.round(n) : n.toFixed(1)}m`;
  }

  function currentType() {
    const m = KINDS[state.kind];
    const v = +($("elemType").value || m.types[0].v);
    const found = m.types.find((t) => +t.v === v) || m.types[0];
    if (state.kind === "thres") {
      return { ...found, shape: $("thresMode").value || "doorsill" };
    }
    return found;
  }

  function updateWallsHint() {
    const el = $("wallsHint");
    if (!el) return;
    if (state.kind === "thres") {
      el.textContent = $("thresMode").value === "rect"
        ? "문턱(사각형): 드래그하여 원하는 크기의 사각형으로 지정합니다."
        : "문턱(직선): 문틈을 따라 드래그하여 직선 띠로 지정합니다.";
    } else if (state.kind === "carpet") {
      el.textContent = "카펫: 드래그로 추가하고 목록에서 카펫별 청소 전략을 설정하세요.";
    } else {
      el.textContent = "지도에서 드래그로 추가 · 본체 드래그=이동 · 점=크기 조절 · X=삭제";
    }
  }

  /* ---------- Zoom & Pan ---------- */
  function mapFitWidth() {
    const cw = mapWrap.clientWidth, ch = mapWrap.clientHeight;
    const ar = (state.meta.img_w || 1) / (state.meta.img_h || 1);
    return Math.min(cw, ch * ar);
  }

  function clampPan() {
    const mx = mapWrap.clientWidth * 0.9, my = mapWrap.clientHeight * 0.9;
    state.panX = Math.max(-mx, Math.min(mx, state.panX));
    state.panY = Math.max(-my, Math.min(my, state.panY));
  }

  function layoutMap() {
    if (!state.meta) return;
    const fitW = mapFitWidth();
    mapInner.style.width = `${fitW * state.zoom}px`;
    mapInner.style.margin = "0 auto";
    mapInner.style.transform = `translate(${state.panX}px, ${state.panY}px)`;
  }

  function applyZoom(z, anchor) {
    const oldZ = state.zoom;
    const nextZ = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, z));
    if (anchor && nextZ !== oldZ && state.meta) {
      const fitW = mapFitWidth();
      const base0 = Math.max(0, (mapWrap.clientWidth - fitW * oldZ) / 2);
      const qx = (anchor.x - (base0 + state.panX)) / oldZ;
      const qy = (anchor.y - state.panY) / oldZ;
      const base1 = Math.max(0, (mapWrap.clientWidth - fitW * nextZ) / 2);
      state.panX = anchor.x - base1 - qx * nextZ;
      state.panY = anchor.y - qy * nextZ;
      clampPan();
    }
    state.zoom = nextZ;
    layoutMap();
    $("zoomVal").textContent = `${Math.round(state.zoom * 100)}%`;
    drawAll();
  }

  $("zoomIn").onclick = () => applyZoom(state.zoom * 1.2);
  $("zoomOut").onclick = () => applyZoom(state.zoom / 1.2);
  $("zoomFit").onclick = () => { state.panX = 0; state.panY = 0; applyZoom(1); };
  mapWrap.addEventListener("wheel", (e) => {
    if (!state.meta || !(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    const r = mapWrap.getBoundingClientRect();
    applyZoom(state.zoom * (e.deltaY < 0 ? 1.12 : 1 / 1.12), {
      x: e.clientX - r.left,
      y: e.clientY - r.top,
    });
  }, { passive: false });

  /* ---------- Viewport HiDPI Canvas & Crisp DOM Labels ---------- */
  function themeColors() {
    const t = document.documentElement.dataset.theme || "system";
    const dark = t === "dark" || (t === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
    return {
      dark,
      handle: dark ? "#fff" : "#15211f",
      trace: dark ? "rgba(255,255,255,.9)" : "rgba(18,30,28,.88)",
      traceHalf: dark ? "rgba(255,255,255,.45)" : "rgba(18,30,28,.45)",
      robotOuter: dark ? "#f4fffc" : "#15211f",
      robotInner: dark ? "#101614" : "#fff",
      robotDir: "#2cd5ae",
      stationFill: dark ? "#101614" : "#fff",
      stationBorder: dark ? "#f4fffc" : "#15211f",
      stationBolt: "#2cd5ae",
    };
  }

  function renderDomLabels(items) {
    if (!mapLabels) return;
    const frag = document.createDocumentFragment();
    for (const it of items) {
      const div = document.createElement("div");
      div.className = `map-label ${it.cls}`;
      div.style.setProperty("--lx", `${it.x.toFixed(1)}px`);
      div.style.setProperty("--ly", `${it.y.toFixed(1)}px`);
      div.textContent = it.text;
      frag.appendChild(div);
    }
    mapLabels.replaceChildren(frag);
  }

  function drawAll() {
    if (!state.meta) return;
    const t = mapTransform();
    if (!t) return;

    const dpr = window.devicePixelRatio || 1;
    const targetW = Math.max(1, Math.round(t.wrapW * dpr));
    const targetH = Math.max(1, Math.round(t.wrapH * dpr));
    if (mapCv.width !== targetW || mapCv.height !== targetH) {
      mapCv.width = targetW;
      mapCv.height = targetH;
    }

    const ctx = mapCv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, t.wrapW, t.wrapH);

    const tc = themeColors();
    const domLabels = [];
    // CSS pixels per 5cm scene unit at current zoom — scales robot/dock/trace proportionally
    const pxPerUnit = (state.meta.scale || 4) * t.sx;

    const drawDot = (sp, color, r = 5.5) => {
      ctx.save();
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(sp[0], sp[1], r, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    };

    const drawX = (sp, r = 8) => {
      ctx.save();
      ctx.fillStyle = "rgba(18,24,22,.92)";
      ctx.beginPath();
      ctx.arc(sp[0], sp[1], r, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2;
      const d = r * 0.42;
      ctx.beginPath();
      ctx.moveTo(sp[0] - d, sp[1] - d); ctx.lineTo(sp[0] + d, sp[1] + d);
      ctx.moveTo(sp[0] + d, sp[1] - d); ctx.lineTo(sp[0] - d, sp[1] + d);
      ctx.stroke();
      ctx.restore();
    };

    /* Rooms */
    if (state.tool === "room") {
      const k = state.meta.scale || 1;
      state.rooms.forEach((rm) => {
        const order = state.selectedRooms.indexOf(rm.room_id);
        const sel = order >= 0;
        if (sel) {
          ctx.save();
          ctx.beginPath();
          (rm.spans || []).forEach(([y, x0, x1]) => {
            const [sx0, sy0] = mapToScreen(x0, y, t);
            ctx.rect(sx0, sy0, (x1 - x0) * t.sx, k * t.sy);
          });
          ctx.clip();
          ctx.strokeStyle = "rgba(44,213,174,.75)";
          ctx.lineWidth = 1.4;
          const [bx0, by0] = mapToScreen(rm.bbox[0], rm.bbox[1], t);
          const [bx1, by1] = mapToScreen(rm.bbox[2], rm.bbox[3], t);
          const hh = by1 - by0;
          for (let x = bx0 - hh; x < bx1 + hh; x += 9) {
            ctx.beginPath();
            ctx.moveTo(x, by0);
            ctx.lineTo(x + hh, by1);
            ctx.stroke();
          }
          ctx.restore();
        }
        if (rm.lx != null) {
          const [lx, ly] = mapToScreen(rm.lx, rm.ly, t);
          domLabels.push({
            x: lx,
            y: ly,
            text: sel ? `${rm.name} (${order + 1})` : rm.name,
            cls: sel ? "room-sel" : "room",
          });
        }
      });
    }

    /* Cleaning Trace (scales proportionally with zoom) */
    for (const seg of state.live.trace || []) {
      const pts = seg.p || [];
      if (pts.length < 2) continue;
      ctx.save();
      ctx.strokeStyle = seg.m === 1 ? tc.traceHalf : tc.trace;
      ctx.lineWidth = Math.max(1, (seg.m === 0 ? 0.55 : 1.0) * pxPerUnit);
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.beginPath();
      const [s0x, s0y] = mapToScreen(pts[0][0], pts[0][1], t);
      ctx.moveTo(s0x, s0y);
      for (let i = 1; i < pts.length; i++) {
        const [six, siy] = mapToScreen(pts[i][0], pts[i][1], t);
        ctx.lineTo(six, siy);
      }
      ctx.stroke();
      ctx.restore();
    }

    /* Dock / Charging Station (scales proportionally with zoom) */
    if (state.dock) {
      const [dx, dy] = mapToScreen(state.dock.x, state.dock.y, t);
      const side = Math.max(16, 6.8 * pxPerUnit);
      const hh = side / 2;
      ctx.save();
      ctx.fillStyle = tc.stationFill;
      ctx.strokeStyle = tc.stationBorder;
      ctx.lineWidth = Math.max(1.6, side * 0.08);
      ctx.beginPath();
      ctx.roundRect(dx - hh, dy - hh, side, side, side * 0.22);
      ctx.fill();
      ctx.stroke();
      // Crisp lightning bolt scaled to station size
      const bolt = [[0.10, -0.31], [-0.22, 0.04], [-0.03, 0.04], [-0.10, 0.31], [0.22, -0.05], [0.03, -0.05]];
      ctx.fillStyle = tc.stationBolt;
      ctx.strokeStyle = tc.stationBolt;
      ctx.lineWidth = Math.max(1.2, side * 0.06);
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.beginPath();
      bolt.forEach(([bx, by], i) => {
        const X = dx + bx * side, Y = dy + by * side;
        if (i) ctx.lineTo(X, Y); else ctx.moveTo(X, Y);
      });
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }

    /* Robot Vacuum (scales proportionally with zoom: ~35cm physical diameter) */
    if (state.live.pos) {
      const [rx, ry] = mapToScreen(state.live.pos.x, state.live.pos.y, t);
      const R = Math.max(8, 3.5 * pxPerUnit);
      ctx.save();
      ctx.fillStyle = tc.robotOuter;
      ctx.beginPath(); ctx.arc(rx, ry, R, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = tc.robotInner;
      ctx.beginPath(); ctx.arc(rx, ry, R * 0.78, 0, Math.PI * 2); ctx.fill();
      const ang = -(state.live.pos.a || 0) / 100;
      ctx.strokeStyle = tc.robotDir;
      ctx.lineWidth = Math.max(2, R * 0.30);
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(rx, ry);
      ctx.lineTo(rx + Math.cos(ang) * R * 0.6, ry + Math.sin(ang) * R * 0.6);
      ctx.stroke();
      ctx.restore();
    }

    /* Saved / Edited Elements */
    state.elems.forEach((el) => {
      if (el.deleted) return;
      const active = state.tool === "walls" && el.kind === state.kind;
      const baseCol = KINDS[el.kind].color;
      const col = el.isNew ? "#22c55e" : (el.dirty ? "#ffc107" : baseCol);
      const sa = mapToScreen(el.a[0], el.a[1], t);
      const sb = mapToScreen(el.b[0], el.b[1], t);

      ctx.save();
      ctx.globalAlpha = active ? 1 : 0.78;

      if (el.shape === "doorsill") {
        const quad = doorsillQuadPx(el.a, el.b, el.type).map((p) => mapToScreen(p[0], p[1], t));
        ctx.fillStyle = el.legacyBroken ? "rgba(217,71,63,0.28)" : "rgba(255,140,0,0.34)";
        ctx.strokeStyle = el.legacyBroken ? "#d9473f" : col;
        ctx.lineWidth = active ? 2.4 : 1.8;
        ctx.beginPath();
        ctx.moveTo(quad[0][0], quad[0][1]);
        for (let i = 1; i < 4; i++) ctx.lineTo(quad[i][0], quad[i][1]);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(sa[0], sa[1]);
        ctx.lineTo(sb[0], sb[1]);
        ctx.stroke();
      } else if (el.shape === "line") {
        ctx.strokeStyle = col;
        ctx.lineWidth = active ? 4.5 : 3.5;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(sa[0], sa[1]);
        ctx.lineTo(sb[0], sb[1]);
        ctx.stroke();
      } else {
        const x0 = Math.min(sa[0], sb[0]), y0 = Math.min(sa[1], sb[1]);
        const x1 = Math.max(sa[0], sb[0]), y1 = Math.max(sa[1], sb[1]);
        ctx.fillStyle = col + "38";
        ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
        ctx.strokeStyle = col;
        ctx.lineWidth = active ? 2.8 : 2.1;
        ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
      }
      ctx.restore();

      if (active) {
        const num = el.isNew ? "새" : `#${el.id}`;
        const suffix = el.legacyBroken ? " · 복구필요" : "";
        const lbl = el.kind === "thres"
          ? `${num} ${el.type === 1 ? "미닫이" : "문지방"}${suffix}`
          : el.kind === "carpet" && el.pref?.custom
            ? `${num} 카펫 (${CARPET_STRAT[el.pref.prefer]})`
            : `${num} ${KINDS[el.kind].label}`;
        const lx = (sa[0] + sb[0]) / 2;
        const ly = Math.min(sa[1], sb[1]) - 15;
        domLabels.push({ x: lx, y: ly, text: lbl, cls: el.legacyBroken ? "elem-warn" : "elem" });

        if (el.shape === "doorsill" || el.shape === "line") {
          drawDot(sa, tc.handle, 5);
          drawDot(sb, tc.handle, 5);
          const mid = [(sa[0] + sb[0]) / 2, (sa[1] + sb[1]) / 2];
          const nx = -(sb[1] - sa[1]), ny = sb[0] - sa[0];
          const len = Math.hypot(nx, ny) || 1;
          drawX([mid[0] - (nx / len) * 16, mid[1] - (ny / len) * 16]);
        } else {
          const x0 = Math.min(sa[0], sb[0]), y0 = Math.min(sa[1], sb[1]);
          const x1 = Math.max(sa[0], sb[0]), y1 = Math.max(sa[1], sb[1]);
          drawDot([x0, y0], tc.handle, 5.5);
          drawDot([x1, y1], tc.handle, 5.5);
          drawX([x1, y0]);
        }
      }
    });

    /* Zones (max 10) */
    if (state.tool === "zone" || state.zoneTask) {
      state.zones.forEach((z, idx) => {
        const [x0, y0] = mapToScreen(z.x0, z.y0, t);
        const [x1, y1] = mapToScreen(z.x1, z.y1, t);
        ctx.save();
        ctx.fillStyle = "rgba(44,213,174,.18)";
        ctx.strokeStyle = "#2cd5ae";
        ctx.lineWidth = 2.2;
        if (!state.zoneTask) ctx.setLineDash([6, 4]);
        ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
        ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
        ctx.restore();
        if (!state.zoneTask) {
          drawDot([x0, y0], tc.handle, 5.5);
          drawDot([x1, y1], tc.handle, 5.5);
          drawX([x1, y0]);
        }
        domLabels.push({
          x: (x0 + x1) / 2,
          y: y0 - 13,
          text: state.zoneTask ? `구역 ${idx + 1} · 청소 중` : `구역 ${idx + 1}`,
          cls: "zone",
        });
      });
    }

    /* Draft Preview */
    if (state.draft?.b) {
      const a = state.draft.a, b = state.draft.b;
      const sa = mapToScreen(a[0], a[1], t);
      const sb = mapToScreen(b[0], b[1], t);
      if (state.tool === "walls" && state.draft.shape === "doorsill") {
        const quad = doorsillQuadPx(a, b, state.draft.type).map((p) => mapToScreen(p[0], p[1], t));
        ctx.save();
        ctx.fillStyle = "rgba(34,197,94,.32)";
        ctx.strokeStyle = "#22c55e";
        ctx.lineWidth = 2.4;
        ctx.beginPath();
        ctx.moveTo(quad[0][0], quad[0][1]);
        for (let i = 1; i < 4; i++) ctx.lineTo(quad[i][0], quad[i][1]);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
        ctx.restore();
        const wM = dist(a, b) / (state.meta.scale || 1) * metersPerUnit();
        const hM = state.draft.type === 1 ? 0.1 : 0.2;
        domLabels.push({
          x: (sa[0] + sb[0]) / 2,
          y: Math.min(sa[1], sb[1]) - 15,
          text: `${fmtMeters(wM)} × ${hM}m`,
          cls: "size",
        });
      } else if (state.tool === "zone" || (state.tool === "walls" && state.draft.shape === "rect")) {
        const x0 = Math.min(sa[0], sb[0]), y0 = Math.min(sa[1], sb[1]);
        const x1 = Math.max(sa[0], sb[0]), y1 = Math.max(sa[1], sb[1]);
        ctx.save();
        ctx.fillStyle = "rgba(44,213,174,.16)";
        ctx.strokeStyle = "#22c55e";
        ctx.lineWidth = 2;
        ctx.setLineDash([4, 4]);
        ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
        ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
        ctx.restore();
        const wM = Math.abs(b[0] - a[0]) / (state.meta.scale || 1) * metersPerUnit();
        const hM = Math.abs(b[1] - a[1]) / (state.meta.scale || 1) * metersPerUnit();
        domLabels.push({
          x: (x0 + x1) / 2,
          y: (y0 + y1) / 2,
          text: `${fmtMeters(wM)} × ${fmtMeters(hM)}`,
          cls: "size",
        });
      } else {
        ctx.save();
        ctx.strokeStyle = "#22c55e";
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(sa[0], sa[1]);
        ctx.lineTo(sb[0], sb[1]);
        ctx.stroke();
        ctx.restore();
      }
    }

    renderDomLabels(domLabels);
  }

  /* ---------- Hit Testing & Mouse Interaction ---------- */
  function hitRoom(px, py) {
    const k = state.meta?.scale || 1;
    for (const rm of state.rooms) {
      for (const [y, x0, x1] of rm.spans || []) {
        if (py >= y && py < y + k && px >= x0 && px <= x1) return rm;
      }
    }
    return null;
  }

  function hitZone(p) {
    const t = mapTransform();
    const r = HIT_PX / (t ? t.sx : 1);
    for (let i = state.zones.length - 1; i >= 0; i--) {
      const z = state.zones[i];
      if (dist(p, [z.x1, z.y0]) < r) return { kind: "del", ref: z };
      if (dist(p, [z.x0, z.y0]) < r) return { kind: "pt-a", ref: z };
      if (dist(p, [z.x1, z.y1]) < r) return { kind: "pt-b", ref: z };
      if (p[0] >= z.x0 && p[0] <= z.x1 && p[1] >= z.y0 && p[1] <= z.y1) return { kind: "move", ref: z };
    }
    return null;
  }

  function hitElem(p) {
    const t = mapTransform();
    const sx = t ? t.sx : 1;
    const r = HIT_PX / sx;
    const list = state.elems.filter((e) => e.kind === state.kind && !e.deleted);
    for (let i = list.length - 1; i >= 0; i--) {
      const el = list[i];
      if (el.shape === "doorsill" || el.shape === "line") {
        const mid = [(el.a[0] + el.b[0]) / 2, (el.a[1] + el.b[1]) / 2];
        const nx = -(el.b[1] - el.a[1]), ny = el.b[0] - el.a[0];
        const len = Math.hypot(nx, ny) || 1;
        const delPt = [mid[0] - (nx / len) * (16 / sx), mid[1] - (ny / len) * (16 / sx)];
        if (dist(p, delPt) < r) return { kind: "del", ref: el };
        if (dist(p, el.a) < r) return { kind: "pt-a", ref: el };
        if (dist(p, el.b) < r) return { kind: "pt-b", ref: el };
        if (el.shape === "doorsill" && pointInPoly(p, doorsillQuadPx(el.a, el.b, el.type))) {
          return { kind: "move", ref: el };
        }
        if (segDist(p, el.a, el.b) < 9 / sx) return { kind: "move", ref: el };
      } else {
        const x0 = Math.min(el.a[0], el.b[0]), y0 = Math.min(el.a[1], el.b[1]);
        const x1 = Math.max(el.a[0], el.b[0]), y1 = Math.max(el.a[1], el.b[1]);
        if (dist(p, [x1, y0]) < r) return { kind: "del", ref: el };
        if (dist(p, [x0, y0]) < r) return { kind: "pt-a", ref: el };
        if (dist(p, [x1, y1]) < r) return { kind: "pt-b", ref: el };
        if (p[0] >= x0 && p[0] <= x1 && p[1] >= y0 && p[1] <= y1) return { kind: "move", ref: el };
      }
    }
    return null;
  }

  mapWrap.addEventListener("mousedown", (e) => {
    if (!state.meta) return;
    if (e.button === 1 || e.button === 2 || (e.button === 0 && state.tool === "full")) {
      e.preventDefault();
      state.pan = { x: e.clientX, y: e.clientY, ox: state.panX, oy: state.panY };
      mapWrap.style.cursor = "grabbing";
    }
  }, { capture: true });

  window.addEventListener("mousemove", (e) => {
    if (!state.pan) return;
    state.panX = state.pan.ox + (e.clientX - state.pan.x);
    state.panY = state.pan.oy + (e.clientY - state.pan.y);
    clampPan();
    layoutMap();
    drawAll();
  }, { capture: true });

  window.addEventListener("mouseup", () => {
    if (!state.pan) return;
    state.pan = null;
    mapWrap.style.cursor = state.tool === "full" ? "grab" : "crosshair";
  }, { capture: true });

  mapCv.addEventListener("mousedown", (e) => {
    if (!state.meta || e.button !== 0 || state.tool === "full") return;
    const p = evtPos(e);

    if (state.tool === "room") {
      if (state.cleaningLock) { toast("청소 중에는 방을 변경할 수 없습니다."); return; }
      const rm = hitRoom(p[0], p[1]);
      if (rm?.room_id != null) {
        const idx = state.selectedRooms.indexOf(rm.room_id);
        if (idx >= 0) state.selectedRooms.splice(idx, 1);
        else state.selectedRooms.push(rm.room_id);
        renderRooms();
        drawAll();
      }
      return;
    }

    if (state.tool === "zone") {
      if (state.cleaningLock || state.zoneTask) { toast("청소 중에는 구역을 수정할 수 없습니다."); return; }
      const h = hitZone(p);
      if (h) {
        if (h.kind === "del") {
          state.zones = state.zones.filter((z) => z !== h.ref);
          renderZoneInfo();
          drawAll();
          return;
        }
        state.drag = { hit: h, start: p, orig: { a: [h.ref.x0, h.ref.y0], b: [h.ref.x1, h.ref.y1] } };
        return;
      }
    }

    if (state.tool === "walls") {
      const h = hitElem(p);
      if (h) {
        if (h.kind === "del") {
          h.ref.deleted = true;
          renderElems();
          drawAll();
          return;
        }
        state.drag = { hit: h, start: p, orig: { a: [...h.ref.a], b: [...h.ref.b] } };
        return;
      }
    }

    const ct = currentType();
    state.draft = { a: p, b: null, type: +ct.v, shape: ct.shape, downAt: p };
    drawAll();
  });

  mapCv.addEventListener("mousemove", (e) => {
    if (!state.meta || state.pan) return;
    const p = evtPos(e);
    if (state.drag) {
      const dx = p[0] - state.drag.start[0], dy = p[1] - state.drag.start[1];
      const el = state.drag.hit.ref, o = state.drag.orig;
      if (state.drag.hit.kind === "move") {
        if (state.tool === "zone") {
          el.x0 = o.a[0] + dx; el.y0 = o.a[1] + dy; el.x1 = o.b[0] + dx; el.y1 = o.b[1] + dy;
        } else {
          el.a = [o.a[0] + dx, o.a[1] + dy]; el.b = [o.b[0] + dx, o.b[1] + dy];
          if (!el.isNew) { el.dirty = true; el.legacyBroken = false; }
        }
      } else if (state.drag.hit.kind === "pt-a") {
        if (state.tool === "zone") {
          el.x0 = Math.min(p[0], el.x1 - 12); el.y0 = Math.min(p[1], el.y1 - 12);
        } else if (el.shape === "rect") {
          el.a = p; el.b = [Math.max(o.a[0], o.b[0]), Math.max(o.a[1], o.b[1])];
          if (!el.isNew) { el.dirty = true; el.legacyBroken = false; }
        } else {
          el.a = p;
          if (!el.isNew) { el.dirty = true; el.legacyBroken = false; }
        }
      } else if (state.drag.hit.kind === "pt-b") {
        if (state.tool === "zone") {
          el.x1 = Math.max(p[0], el.x0 + 12); el.y1 = Math.max(p[1], el.y0 + 12);
        } else if (el.shape === "rect") {
          el.a = [Math.min(o.a[0], o.b[0]), Math.min(o.a[1], o.b[1])]; el.b = p;
          if (!el.isNew) { el.dirty = true; el.legacyBroken = false; }
        } else {
          el.b = p;
          if (!el.isNew) { el.dirty = true; el.legacyBroken = false; }
        }
      }
      drawAll();
      return;
    }
    if (state.draft) {
      state.draft.b = p;
      drawAll();
    }
  });

  mapCv.addEventListener("mouseup", (e) => {
    if (!state.meta || state.pan) return;
    if (state.drag) {
      if (state.tool === "zone") renderZoneInfo();
      else renderElems();
      state.drag = null;
      return;
    }
    if (!state.draft) return;
    const p = evtPos(e);
    const a = state.draft.a;
    const t = mapTransform();
    if (dist(a, p) * (t ? t.sx : 1) < 10) {
      toast("너무 짧거나 작습니다. 드래그하여 그려주세요.");
      state.draft = null;
      drawAll();
      return;
    }
    if (state.tool === "zone") {
      if (state.zones.length >= 10) {
        toast("구역은 최대 10개까지 가능합니다.");
      } else {
        state.zones.push({
          id: state.seq++,
          x0: Math.min(a[0], p[0]), y0: Math.min(a[1], p[1]),
          x1: Math.max(a[0], p[0]), y1: Math.max(a[1], p[1]),
        });
        renderZoneInfo();
      }
    } else if (state.tool === "walls") {
      if (state.kind === "thres" && state.elems.filter((x) => x.kind === "thres" && !x.deleted).length >= 10) {
        toast("문턱은 최대 10개까지 등록할 수 있습니다.");
      } else if (state.kind === "carpet" && state.elems.filter((x) => x.kind === "carpet" && !x.deleted).length >= 20) {
        toast("카펫은 최대 20개까지 등록할 수 있습니다.");
      } else {
        const finalA = state.draft.shape === "rect" ? [Math.min(a[0], p[0]), Math.min(a[1], p[1])] : [...a];
        const finalB = state.draft.shape === "rect" ? [Math.max(a[0], p[0]), Math.max(a[1], p[1])] : [...p];
        state.elems.push({
          key: `n${state.seq++}`,
          kind: state.kind,
          id: null,
          type: state.draft.type,
          shape: state.draft.shape,
          a: finalA,
          b: finalB,
          pref: null,
          isNew: true,
          dirty: false,
          deleted: false,
          legacyBroken: false,
        });
        renderElems();
        updateWallsHint();
      }
    }
    state.draft = null;
    drawAll();
  });

  mapCv.addEventListener("contextmenu", (e) => e.preventDefault());

  /* ---------- UI Panels & Lists ---------- */
  function renderRooms() {
    const box = $("roomChips");
    box.innerHTML = "";
    state.rooms.forEach((rm) => {
      if (rm.room_id == null) return;
      const order = state.selectedRooms.indexOf(rm.room_id);
      const b = document.createElement("button");
      b.type = "button";
      b.className = "chip" + (order >= 0 ? " sel" : "") + (state.cleaningLock ? " disabled" : "");
      b.disabled = state.cleaningLock;
      b.textContent = order >= 0 ? `${order + 1}. ${rm.name}` : rm.name;
      b.onclick = () => {
        if (state.cleaningLock) return;
        const idx = state.selectedRooms.indexOf(rm.room_id);
        if (idx >= 0) state.selectedRooms.splice(idx, 1);
        else state.selectedRooms.push(rm.room_id);
        renderRooms();
        drawAll();
      };
      box.appendChild(b);
    });
  }

  function renderZoneInfo() {
    $("zoneCountLabel").textContent = `${state.zones.length}/10`;
  }

  function renderKindChips() {
    document.querySelectorAll("#kindChips .chip").forEach((b) => {
      b.classList.toggle("sel", b.dataset.kind === state.kind);
    });
    $("thresModeBlock").classList.toggle("hidden", state.kind !== "thres");
    const meta = KINDS[state.kind];
    const sel = $("elemType");
    sel.innerHTML = "";
    meta.types.forEach((t) => {
      const o = document.createElement("option");
      o.value = t.v;
      o.textContent = t.l;
      sel.appendChild(o);
    });
    $("typeBlock").style.display = meta.types.length > 1 ? "" : "none";
    updateWallsHint();
  }

  $("thresMode").onchange = () => {
    updateWallsHint();
  };

  function isPrefDirty(e) {
    if (e.kind !== "carpet" || e.deleted) return false;
    const orig = state.original.find((x) => x.key === e.key)?.pref || null;
    return JSON.stringify(e.pref || null) !== JSON.stringify(orig);
  }

  function renderElems() {
    const list = state.elems.filter((e) => e.kind === state.kind && !e.deleted);
    const brokenThres = state.elems.filter((e) => e.kind === "thres" && !e.deleted && e.legacyBroken);
    $("legacyThresWarn").classList.toggle("hidden", !(state.kind === "thres" && brokenThres.length > 0));

    const adds = state.elems.filter((e) => e.isNew && !e.deleted).length;
    const mods = state.elems.filter((e) => e.dirty && !e.isNew && !e.deleted).length;
    const dels = state.elems.filter((e) => e.deleted && !e.isNew).length;
    const prefMods = state.elems.filter((e) => !e.isNew && isPrefDirty(e)).length;
    const total = adds + mods + dels + prefMods;

    $("wallsSaveBtn").disabled = total === 0;
    $("wallsSaveBtn").textContent = total
      ? `저장 (${[adds ? `추가 ${adds}` : "", mods ? `수정 ${mods}` : "", prefMods ? `전략 ${prefMods}` : "", dels ? `삭제 ${dels}` : ""].filter(Boolean).join(", ")})`
      : "변경 없음";
    $("elemCountDim").textContent = `${list.length}개`;

    const box = $("elemList");
    if (!list.length) {
      box.innerHTML = '<span class="hint">등록된 항목이 없습니다.</span>';
      return;
    }

    box.innerHTML = list.map((e) => {
      const A = pxToScene(e.a[0], e.a[1]), B = pxToScene(e.b[0], e.b[1]);
      const num = e.isNew ? "새" : `#${e.id}`;
      const statusTag = e.isNew ? "추가" : (e.dirty || isPrefDirty(e) ? "변경됨" : "저장됨");
      const title = e.kind === "thres"
        ? `${e.type === 1 ? "미닫이" : "문지방"} (${e.shape === "rect" ? "사각형" : "직선"})`
        : e.kind === "virtual"
          ? (e.type === 2 ? "금지구역" : "가상벽")
          : KINDS[e.kind].label;

      let extra = "";
      if (e.kind === "thres") {
        extra = `<div class="item-actions">
          ${e.shape === "doorsill" ? `<button type="button" class="mini-btn" data-flip="${e.key}" title="띠가 돌출되는 방향을 반대로 뒤집습니다">방향 반전</button>` : ""}
          <button type="button" class="mini-btn" data-toggle-type="${e.key}">${e.type === 1 ? "문지방으로" : "미닫이로"}</button>
          <button type="button" class="mini-btn danger" data-del="${e.key}">삭제</button>
        </div>`;
      } else if (e.kind === "carpet") {
        const open = state.expandedCarpets.has(e.key);
        const p = e.pref?.custom ? e.pref : { custom: false, prefer: 0, boost: false, twice: false, first: false };
        extra = `<div class="item-actions">
          <button type="button" class="mini-btn" data-expand="${e.key}">${open ? "전략 접기 ▴" : "개별 전략 ▾"}</button>
          <button type="button" class="mini-btn danger" data-del="${e.key}">삭제</button>
        </div>`;
        if (open) {
          extra += `<div class="carpet-panel">
            <label class="switch"><input type="checkbox" data-c-custom="${e.key}" ${p.custom ? "checked" : ""}><span>개별 전략 사용</span></label>
            ${p.custom ? `
              <div class="seg">${CARPET_STRAT.map((n, i) => `<button type="button" data-c-strat="${e.key}:${i}" class="${p.prefer === i ? "active" : ""}">${n}</button>`).join("")}</div>
              ${p.prefer === 0 ? `
                <label class="switch"><input type="checkbox" data-c-opt="${e.key}:boost" ${p.boost ? "checked" : ""}><span>카펫 부스트</span></label>
                <label class="switch"><input type="checkbox" data-c-opt="${e.key}:twice" ${p.twice ? "checked" : ""}><span>카펫 2회 청소</span></label>
                <label class="switch"><input type="checkbox" data-c-opt="${e.key}:first" ${p.first ? "checked" : ""}><span>카펫 먼저 청소</span></label>
              ` : ""}
            ` : `<p class="hint">전역 카펫 설정을 따릅니다.</p>`}
          </div>`;
        }
      } else {
        extra = `<div class="item-actions"><button type="button" class="mini-btn danger" data-del="${e.key}">삭제</button></div>`;
      }

      return `<div class="item">
        <div class="item-top">
          <span><b>${num}</b> ${title} · ${statusTag} ${e.legacyBroken ? '<span class="badge-warn">복구필요</span>' : ""}</span>
          <span class="mono">(${A})→(${B})</span>
        </div>
        ${extra}
      </div>`;
    }).join("");

    box.querySelectorAll("[data-del]").forEach((b) => {
      b.onclick = () => {
        const el = state.elems.find((x) => x.key === b.dataset.del);
        if (el) { el.deleted = true; renderElems(); drawAll(); }
      };
    });
    box.querySelectorAll("[data-flip]").forEach((b) => {
      b.onclick = () => {
        const el = state.elems.find((x) => x.key === b.dataset.flip);
        if (el) {
          const tmp = el.a;
          el.a = el.b;
          el.b = tmp;
          if (!el.isNew) { el.dirty = true; el.legacyBroken = false; }
          renderElems();
          drawAll();
        }
      };
    });
    box.querySelectorAll("[data-toggle-type]").forEach((b) => {
      b.onclick = () => {
        const el = state.elems.find((x) => x.key === b.dataset.toggleType);
        if (el) {
          el.type = el.type === 1 ? 2 : 1;
          if (!el.isNew) { el.dirty = true; el.legacyBroken = false; }
          renderElems();
          drawAll();
        }
      };
    });
    box.querySelectorAll("[data-expand]").forEach((b) => {
      b.onclick = () => {
        const k = b.dataset.expand;
        if (state.expandedCarpets.has(k)) state.expandedCarpets.delete(k);
        else state.expandedCarpets.add(k);
        renderElems();
      };
    });
    box.querySelectorAll("[data-c-custom]").forEach((cb) => {
      cb.onchange = () => {
        const el = state.elems.find((x) => x.key === cb.dataset.cCustom);
        if (el) {
          el.pref = cb.checked ? { custom: true, prefer: 0, boost: false, twice: false, first: false } : null;
          renderElems();
          drawAll();
        }
      };
    });
    box.querySelectorAll("[data-c-strat]").forEach((b) => {
      b.onclick = () => {
        const [k, v] = b.dataset.cStrat.split(":");
        const el = state.elems.find((x) => x.key === k);
        if (el?.pref) { el.pref.prefer = +v; renderElems(); drawAll(); }
      };
    });
    box.querySelectorAll("[data-c-opt]").forEach((cb) => {
      cb.onchange = () => {
        const [k, opt] = cb.dataset.cOpt.split(":");
        const el = state.elems.find((x) => x.key === k);
        if (el?.pref) { el.pref[opt] = cb.checked; renderElems(); }
      };
    });
  }

  $("repairLegacyBtn").onclick = () => {
    let count = 0;
    state.elems.forEach((e) => {
      if (e.kind === "thres" && !e.deleted && e.legacyBroken) {
        e.dirty = true;
        e.legacyBroken = false;
        count++;
      }
    });
    renderElems();
    drawAll();
    if (count) toast(`${count}개의 문턱을 복구 준비했습니다. [저장]을 눌러 적용하세요.`);
  };

  document.querySelectorAll("#kindChips .chip").forEach((b) => {
    b.onclick = () => {
      state.kind = b.dataset.kind;
      renderKindChips();
      renderElems();
      drawAll();
    };
  });

  $("wallsSaveBtn").onclick = async () => {
    const groups = {};
    state.elems.forEach((e) => {
      const g = groups[e.kind] || (groups[e.kind] = { adds: [], updates: [], deletes: [] });
      if (e.deleted && !e.isNew) {
        g.deletes.push(e.id);
        return;
      }
      if (e.deleted) return;
      if (!e.isNew && !e.dirty) return;

      let item;
      if (e.kind === "thres") {
        if (e.shape === "rect") {
          const A = pxToScene(e.a[0], e.a[1]), B = pxToScene(e.b[0], e.b[1]);
          const xa = Math.min(A[0], B[0]), xb = Math.max(A[0], B[0]);
          const ya = Math.min(A[1], B[1]), yb = Math.max(A[1], B[1]);
          item = { type: e.type, shape: "rect", points: [[xa, ya], [xb, ya], [xb, yb], [xa, yb]] };
        } else {
          const quadPx = doorsillQuadPx(e.a, e.b, e.type);
          item = { type: e.type, shape: "doorsill", points: quadPx.map((p) => pxToScene(p[0], p[1])) };
        }
      } else {
        const A = pxToScene(e.a[0], e.a[1]), B = pxToScene(e.b[0], e.b[1]);
        item = { type: e.type, pts: [A[0], A[1], B[0], B[1]] };
      }
      if (e.isNew) g.adds.push(item);
      else g.updates.push({ id: e.id, ...item });
    });

    const jobs = Object.entries(groups).filter(([, g]) => g.adds.length || g.updates.length || g.deletes.length);
    const prefChanges = state.elems.filter((e) => e.kind === "carpet" && !e.deleted && isPrefDirty(e));
    if (!jobs.length && !prefChanges.length) return;

    const beforeIds = new Set(state.elems.filter((e) => e.kind === "carpet" && !e.isNew).map((e) => +e.id));
    $("wallsSaveBtn").disabled = true;
    toast("저장 중… (클라우드 경유)", 30000);
    try {
      const prefItems = [];
      for (const [kind, g] of jobs) {
        const res = await post("/api/walls/save", { kind, ...g });
        if (kind === "carpet") {
          const newCarpets = (res.walls || []).filter((w) => !beforeIds.has(+w.id));
          const used = new Set();
          prefChanges.filter((e) => e.isNew).forEach((e) => {
            const A = pxToScene(e.a[0], e.a[1]), B = pxToScene(e.b[0], e.b[1]);
            const bx0 = Math.min(A[0], B[0]), by0 = Math.min(A[1], B[1]);
            const bx1 = Math.max(A[0], B[0]), by1 = Math.max(A[1], B[1]);
            const match = newCarpets.find((w) => {
              if (used.has(+w.id)) return false;
              const xs = w.points.map((p) => p[0]), ys = w.points.map((p) => p[1]);
              return Math.abs(Math.min(...xs) - bx0) <= 4 && Math.abs(Math.min(...ys) - by0) <= 4 &&
                Math.abs(Math.max(...xs) - bx1) <= 4 && Math.abs(Math.max(...ys) - by1) <= 4;
            });
            if (match) {
              used.add(+match.id);
              prefItems.push({ id: +match.id, ...e.pref });
            }
          });
        }
      }
      prefChanges.filter((e) => !e.isNew).forEach((e) => {
        prefItems.push({
          id: e.id,
          custom: !!e.pref?.custom,
          prefer: e.pref?.prefer || 0,
          boost: !!e.pref?.boost,
          twice: !!e.pref?.twice,
          first: !!e.pref?.first,
        });
      });
      if (prefItems.length) {
        const r = await post("/api/carpet/prefer/batch", { items: prefItems });
        if (!r.ok) throw new Error((r.errors || []).join("; "));
      }
      toast("저장 완료!");
      await loadMap(true);
    } catch (err) {
      toast(`저장 실패: ${err.message}`, 6000);
      await loadMap(true);
    }
  };

  $("wallsCancelBtn").onclick = () => {
    state.elems = clone(state.original);
    state.draft = null;
    state.drag = null;
    renderElems();
    drawAll();
    toast("편집이 취소되었습니다.");
  };

  /* ---------- Tool Switching & Sync ---------- */
  function activateTool(tool) {
    state.tool = tool;
    document.querySelectorAll("#toolTabs .tab").forEach((t) => t.classList.toggle("active", t.dataset.tool === tool));
    $("cleanPane").classList.toggle("hidden", tool === "walls");
    $("wallsPane").classList.toggle("hidden", tool !== "walls");
    $("roomBlock").classList.toggle("hidden", tool !== "room");
    $("zoneBlock").classList.toggle("hidden", tool !== "zone");
    state.draft = null;
    state.drag = null;
    mapCv.style.cursor = tool === "full" ? "grab" : "crosshair";
    drawAll();
  }

  document.querySelectorAll("#toolTabs .tab").forEach((t) => {
    t.onclick = () => activateTool(t.dataset.tool);
  });

  function buildElems() {
    const out = [];
    KIND_ORDER.forEach((key) => {
      const kind = KEY_TO_KIND[key];
      (state.walls?.[key] || []).forEach((e) => {
        const pts = e.pts || [];
        if (pts.length < 2) return;
        if (kind === "thres") {
          const base = e.baseline || pts.slice(0, 2);
          let isCustomRect = false;
          if (!e.legacy_broken && Array.isArray(e.raw_points) && e.raw_points.length === 4) {
            const xs = e.raw_points.map((p) => p[0]);
            const ys = e.raw_points.map((p) => p[1]);
            const axisAligned = new Set(xs).size === 2 && new Set(ys).size === 2;
            if (axisAligned) {
              const w = Math.max(...xs) - Math.min(...xs);
              const h = Math.max(...ys) - Math.min(...ys);
              if (Math.min(w, h) !== doorsillHeightUnits(e.type)) {
                isCustomRect = true;
              }
            }
          }
          const a = isCustomRect ? [Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1]))] : [...base[0]];
          const b = isCustomRect ? [Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))] : [...base[1]];
          out.push({
            key: `${key}:${e.id}`,
            kind,
            id: e.id,
            type: e.type,
            shape: isCustomRect ? "rect" : "doorsill",
            a,
            b,
            legacyBroken: !!e.legacy_broken,
            isNew: false,
            dirty: false,
            deleted: false,
          });
          return;
        }
        const isLine = pts.length === 2;
        const a = isLine ? [...pts[0]] : [Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1]))];
        const b = isLine ? [...pts[1]] : [Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))];
        const pref = kind === "carpet" && e.prefer ? {
          custom: true,
          prefer: +e.prefer.prefer || 0,
          boost: !!+e.prefer.boost,
          twice: !!+e.prefer.twice,
          first: !!+e.prefer.first,
        } : null;
        out.push({
          key: `${key}:${e.id}`,
          kind,
          id: e.id,
          type: e.type,
          shape: isLine ? "line" : "rect",
          a,
          b,
          pref,
          isNew: false,
          dirty: false,
          deleted: false,
        });
      });
    });
    return out;
  }

  async function loadMap(refresh = false) {
    const ph = $("mapPlaceholder"), pt = $("mapPlaceholderText");
    if (!refresh) {
      mapWrap.classList.remove("loaded");
      ph.classList.remove("error");
      pt.textContent = "지도 불러오는 중…";
    }
    try {
      const d = await api(`/api/map/data${refresh ? "?refresh=1" : ""}`);
      state.meta = d.meta;
      state.walls = d.walls_px;
      state.rooms = d.rooms || [];
      state.dock = d.charge || null;
      state.rooms.forEach((rm) => {
        let ws = 0, xs = 0, ys = 0;
        (rm.spans || []).forEach(([y, x0, x1]) => {
          const w = x1 - x0;
          ws += w;
          xs += ((x0 + x1) / 2) * w;
          ys += (y + (state.meta.scale || 1) / 2) * w;
        });
        if (ws) { rm.lx = xs / ws; rm.ly = ys / ws; }
      });

      mapImg.src = `/api/map/image?t=${Date.now()}${refresh ? "&refresh=1" : ""}`;
      await new Promise((res) => { mapImg.onload = res; mapImg.onerror = res; });
      if (!mapImg.naturalWidth) throw new Error("이미지 로드 실패");

      state.elems = buildElems();
      state.original = clone(state.elems);
      renderRooms();
      renderZoneInfo();
      renderKindChips();
      renderElems();
      applyZoom(state.zoom);
      await refreshLive();
      mapWrap.classList.add("loaded");
      ph.classList.remove("error");
    } catch (err) {
      ph.classList.add("error");
      pt.textContent = `지도 불러오기 실패 (${err.message}) — 클릭하여 재시도`;
      ph.onclick = () => { ph.onclick = null; loadMap(true); };
    }
  }

  async function refreshLive() {
    try {
      const d = await api("/api/map/live");
      state.live = { pos: d.pos || null, trace: d.trace || [] };
      drawAll();
    } catch (e) { /* ignore */ }
  }

  function syncFromStatus(s) {
    state.cleaningLock = !!s.has_active_task;
    if (!s.has_active_task) {
      state.zoneTask = false;
      state.lastCleanTool = null;
    } else {
      const t = Number(s.task);
      let nextTool = null;
      if ([2, 3, 4, 5, 6, 7].includes(t)) nextTool = "full";
      else if ([8, 9, 10].includes(t)) nextTool = "room";
      else if ([11, 12, 13].includes(t)) nextTool = "zone";
      if (nextTool && nextTool !== state.lastCleanTool) {
        state.lastCleanTool = nextTool;
        if (state.tool !== "walls") activateTool(nextTool);
      }
      if (s.task_targets && state.meta) {
        let arr = s.task_targets;
        if (typeof arr === "string") { try { arr = JSON.parse(arr); } catch { arr = null; } }
        if (Array.isArray(arr) && arr.length) {
          const nums = arr.map(Number);
          if (nums.length % 8 === 0 && Math.max(...nums.map(Math.abs)) > 50) {
            state.zones = [];
            for (let i = 0; i < nums.length; i += 8) {
              const pts = [];
              for (let j = 0; j < 8; j += 2) pts.push(sceneToPx(nums[i + j], nums[i + j + 1]));
              state.zones.push({
                id: state.seq++,
                x0: Math.min(...pts.map((q) => q[0])),
                y0: Math.min(...pts.map((q) => q[1])),
                x1: Math.max(...pts.map((q) => q[0])),
                y1: Math.max(...pts.map((q) => q[1])),
              });
            }
            state.zoneTask = true;
            renderZoneInfo();
          } else {
            state.selectedRooms = nums.map(Math.round);
            state.zoneTask = false;
            renderRooms();
          }
        }
      }
    }
    renderRooms();
    drawAll();
  }

  async function startContextClean() {
    if (state.tool === "walls") {
      toast("영역·문턱 편집 중입니다. 청소 탭으로 이동하세요.");
      return;
    }
    if (state.tool === "room") {
      if (!state.selectedRooms.length) { toast("청소할 방을 선택하세요."); return; }
      await post("/api/clean/room", { room_ids: state.selectedRooms });
      toast(`${state.selectedRooms.length}개 방 청소 시작`);
      return;
    }
    if (state.tool === "zone") {
      if (!state.zones.length) { toast("청소할 구역을 그리세요."); return; }
      const rects = state.zones.map((z) => {
        const A = pxToScene(z.x0, z.y0), B = pxToScene(z.x1, z.y1);
        return [A[0], A[1], B[0], B[1]];
      });
      await post("/api/clean/zone", { rects });
      state.zoneTask = true;
      toast(`${rects.length}개 구역 청소 시작`);
      drawAll();
      return;
    }
    await post("/api/action", { name: "start" });
    toast("전체 청소 시작");
  }

  $("typeHelp").onclick = () => {
    const info = state.kind === "thres"
      ? {
          title: "문턱 설정 안내",
          html: `<dt>추가 방식: 직선</dt><dd>문틈을 따라 선을 그으면 미닫이(10cm) 또는 문지방(20cm) 두께로 자동 생성됩니다.</dd>
                 <dt>추가 방식: 사각형</dt><dd>금지구역·카펫처럼 드래그하여 원하는 폭과 길이의 사각형으로 지정합니다.</dd>
                 <dt>미닫이 문턱 / 문지방</dt><dd>문 바닥에 레일이 있으면 미닫이 문턱, 돌·목재 턱이 있으면 문지방을 선택하세요.</dd>`,
        }
      : {
          title: "가상벽 / 금지구역",
          html: `<dt>가상벽 (선)</dt><dd>로봇이 넘지 못하는 경계선입니다.</dd>
                 <dt>금지구역 (사각형)</dt><dd>로봇이 진입하지 않는 사각형 구역입니다.</dd>`,
        };
    $("helpTitle").textContent = info.title;
    $("helpBody").innerHTML = info.html;
    $("helpDlg").showModal();
  };

  window.addEventListener("resize", () => { layoutMap(); drawAll(); });

  window.JONR_MAP = { loadMap, refreshLive, syncFromStatus, startContextClean, layoutMap, drawAll };
})();
