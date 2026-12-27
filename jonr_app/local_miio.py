"""Safe local miIO wrapper that strictly blocks notification-triggering properties."""
from __future__ import annotations

import logging
import threading
import time
import warnings
from typing import Any, Iterable

from miio import Device
from miio.exceptions import DeviceException, PayloadDecodeException

from .spec import FORBIDDEN_DIRECT_PROPS, MODEL

warnings.filterwarnings("ignore")


class _MalformedJsonFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if record.levelno >= logging.ERROR and "Unable to parse json" in record.getMessage():
                return False
        except Exception:
            pass
        return True


logging.getLogger("miio.protocol").addFilter(_MalformedJsonFilter())


class SafeLocalMiio:
    """Thread-safe local UDP miIO client with hard guard against 17.32 / 17.36."""

    def __init__(self, ip: str, token: str, did: str = "", timeout: int = 4):
        tok = (token or "").strip()
        if len(tok) != 32 or any(c not in "0123456789abcdefABCDEF" for c in tok):
            raise ValueError("token은 32자리 hex여야 합니다.")
        self.ip = ip.strip()
        self.did = did.strip() or "jonr-web"
        self._lock = threading.RLock()
        self._dev = Device(self.ip, tok, model=MODEL, timeout=timeout)
        self._info_cache: dict[str, Any] | None = None

    def _send(self, method: str, payload: Any, retries: int = 1) -> Any:
        last: Exception | None = None
        for attempt in range(retries):
            try:
                with self._lock:
                    return self._dev.send(method, payload)
            except PayloadDecodeException as exc:
                last = exc
                if method == "get_properties" and attempt + 1 < retries:
                    time.sleep(0.35)
                    continue
                raise
            except DeviceException as exc:
                last = exc
                msg = str(exc).lower()
                if ("unable to recover" in msg or "-9999" in msg or "timeout" in msg) and attempt + 1 < retries:
                    time.sleep(0.6)
                    continue
                raise
        assert last is not None
        raise last

    def get_safe_properties(self, props: Iterable[tuple[int, int]]) -> dict[tuple[int, int], Any]:
        """Read ONLY safe local properties. Raises ValueError if 17.32 or 17.36 is requested."""
        prop_list = [(int(s), int(p)) for s, p in props]
        forbidden = FORBIDDEN_DIRECT_PROPS.intersection(prop_list)
        if forbidden:
            raise ValueError(
                f"Forbidden property {sorted(forbidden)} blocked to prevent Xiaomi Home notification spam"
            )
        out: dict[tuple[int, int], Any] = {}
        last_err: Exception | None = None
        for i in range(0, len(prop_list), 10):
            chunk = prop_list[i:i + 10]
            req = [{"did": f"{s}-{p}", "siid": s, "piid": p} for s, p in chunk]
            try:
                resp = self._send("get_properties", req, retries=2)
            except DeviceException as exc:
                last_err = exc
                continue
            for row in resp or []:
                if not isinstance(row, dict):
                    continue
                try:
                    key = (int(row["siid"]), int(row["piid"]))
                except Exception:
                    continue
                if row.get("code", -1) == 0:
                    out[key] = row.get("value")
        if last_err is not None and not out:
            raise RuntimeError(f"로컬 get_properties 실패: {last_err}")
        return out

    def call_action(self, siid: int, aiid: int, params: list[Any] | None = None) -> Any:
        payload = {
            "did": f"call-{siid}-{aiid}",
            "siid": int(siid),
            "aiid": int(aiid),
            "in": list(params or []),
        }
        try:
            return self._send("action", payload, retries=1)
        except DeviceException as exc:
            raise RuntimeError(f"로컬 action {siid}.{aiid} 실패: {exc}") from exc

    def device_info(self, refresh: bool = False) -> dict[str, Any]:
        if self._info_cache is not None and not refresh:
            return dict(self._info_cache)
        try:
            info = self._dev.info()
            self._info_cache = {
                "model": getattr(info, "model", MODEL),
                "fw": getattr(info, "firmware_version", "?"),
                "hw": getattr(info, "hardware_version", "?"),
                "mac": getattr(info, "mac_address", "?"),
            }
            return dict(self._info_cache)
        except DeviceException as exc:
            raise RuntimeError(f"기기 info 조회 실패: {exc}") from exc
