/* Zero-Spam API & Smart Polling Client */
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(path, opts = {}) {
  opts.headers = { ...(opts.headers || {}), "X-Requested-With": "XMLHttpRequest" };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function post(path, body) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

let _toastTimer = null;
function toast(msg, ms = 3200) {
  const el = $("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("on");
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => el.classList.remove("on"), ms);
}

class SmartScheduler {
  constructor() {
    this.statusTimer = null;
    this.liveTimer = null;
    this.onStatus = null;
    this.onLive = null;
    this.isMoving = false;
  }

  start(onStatus, onLive) {
    this.onStatus = onStatus;
    this.onLive = onLive;
    this._scheduleStatus();
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        this._clearAll();
      } else {
        this.onStatus?.();
        if (this.isMoving) this.onLive?.();
        this._scheduleStatus();
        this._syncLiveTimer();
      }
    });
  }

  setMoving(moving) {
    const next = !!moving;
    if (this.isMoving === next) return;
    this.isMoving = next;
    this._syncLiveTimer();
  }

  _clearAll() {
    clearInterval(this.statusTimer);
    clearInterval(this.liveTimer);
    this.statusTimer = null;
    this.liveTimer = null;
  }

  _scheduleStatus() {
    clearInterval(this.statusTimer);
    this.statusTimer = setInterval(() => {
      if (!document.hidden) this.onStatus?.();
    }, 15000);
  }

  _syncLiveTimer() {
    clearInterval(this.liveTimer);
    this.liveTimer = null;
    if (this.isMoving && !document.hidden) {
      this.liveTimer = setInterval(() => {
        if (!document.hidden && this.isMoving) this.onLive?.();
      }, 8000);
    }
  }
}

window.JONR_API = { $, sleep, api, post, toast, SmartScheduler };
