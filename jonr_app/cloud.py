"""Xiaomi Cloud API client for zero-spam cached telemetry, actions, and KS3 maps."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from typing import Any

import requests

from . import config
from .spec import MODEL

SERVERS = ["cn", "de", "us", "ru", "tw", "sg", "in", "i2"]

TOKEN_EXTRACTOR_COMMIT = "d8bb6a9e6aeff2d38ecc9e4caefcc58f8551e672"
TOKEN_EXTRACTOR_SHA256 = "e4eb8220df0f68c945c21cde5dbc5a0a276e7a035857b568d9423788ef192a30"
TOKEN_EXTRACTOR_URL = (
    "https://raw.githubusercontent.com/PiotrMachowski/"
    "Xiaomi-cloud-tokens-extractor/" + TOKEN_EXTRACTOR_COMMIT + "/token_extractor.py"
)
_EXTRACTOR_PATH = os.path.join(tempfile.gettempdir(), "token_extractor.py")

_XC_MOD = None
_CONN = None
_AUTH_SRV = None


def _valid_extractor(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest() == TOKEN_EXTRACTOR_SHA256
    except OSError:
        return False


def load_connector():
    """Load pinned token_extractor.py verified by SHA256."""
    global _XC_MOD
    if _XC_MOD is not None:
        return _XC_MOD
    if not _valid_extractor(_EXTRACTOR_PATH):
        resp = requests.get(TOKEN_EXTRACTOR_URL, timeout=30)
        resp.raise_for_status()
        digest = hashlib.sha256(resp.content).hexdigest()
        if digest != TOKEN_EXTRACTOR_SHA256:
            raise RuntimeError(f"token_extractor.py SHA256 mismatch: {digest}")
        with open(_EXTRACTOR_PATH, "wb") as fh:
            fh.write(resp.content)
    old_argv = sys.argv
    sys.argv = ["jonr_cloud"]
    try:
        spec = importlib.util.spec_from_file_location("xc_token_pinned", _EXTRACTOR_PATH)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)
        _XC_MOD = module
        return module
    finally:
        sys.argv = old_argv


def _apply_session(conn: Any, sess: dict[str, str]) -> None:
    for key in config.SESSION_KEYS:
        if key in sess:
            setattr(conn, key, sess[key])


def invalidate_cloud() -> None:
    global _CONN, _AUTH_SRV
    _CONN = None
    _AUTH_SRV = None


def _base_url(srv: str) -> str:
    return "https://" + ("" if srv == "cn" else f"{srv}.") + "api.io.mi.com/app"


def get_cloud(prefer: str | None = None):
    """Return `(conn, server)` from cached `.xc_session.json`, or `(None, None)`."""
    global _CONN, _AUTH_SRV
    if _CONN is not None:
        return _CONN, _AUTH_SRV
    sess = config.load_session()
    if not sess:
        return None, None
    try:
        xc = load_connector()
        conn = xc.PasswordXiaomiCloudConnector()
        _apply_session(conn, sess)
        order = ([prefer] if prefer else []) + [s for s in SERVERS if s != prefer]
        for srv in order:
            try:
                resp = conn.get_dev_cnt(srv)
                if isinstance(resp, dict) and resp.get("code") == 0 and "result" in resp:
                    _CONN, _AUTH_SRV = conn, srv
                    return _CONN, _AUTH_SRV
            except Exception:
                continue
    except Exception:
        pass
    return None, None


def validate_session(prefer: str | None = None) -> bool:
    conn, _ = get_cloud(prefer)
    return conn is not None


def _server_order(prefer: str | None = None) -> list[str]:
    cfg_srv = str(config.load_config().get("server") or "").strip()
    order: list[str] = []
    for s in [prefer, cfg_srv, *SERVERS]:
        if s and s not in order:
            order.append(s)
    return order


def _remember_server(srv: str) -> None:
    cfg = config.load_config()
    if cfg and cfg.get("server") != srv:
        cfg["server"] = srv
        config.save_config(cfg)


def get_properties_cached(
    did: str,
    props: tuple[tuple[int, int], ...] | list[tuple[int, int]],
    prefer_server: str | None = None,
) -> tuple[dict[tuple[int, int], Any], dict[tuple[int, int], int], str]:
    """Read properties strictly from Xiaomi Cloud cache (`datasource=3`).

    Zero device contact -> zero Xiaomi Home notification spam.
    """
    conn, _ = get_cloud(prefer_server)
    if conn is None:
        raise RuntimeError("클라우드 세션이 없거나 만료되었습니다. `python setup_cli.py --relogin`으로 로그인하세요.")

    params = [{"did": str(did), "siid": s, "piid": p} for s, p in props]
    payload = {"data": json.dumps({"params": params, "datasource": 3}, separators=(",", ":"))}
    last_err = ""
    for srv in _server_order(prefer_server):
        try:
            resp = conn.execute_api_call_encrypted(_base_url(srv) + "/miotspec/prop/get", payload)
        except Exception as exc:
            last_err = f"{srv}: {exc}"
            continue
        if not isinstance(resp, dict) or resp.get("code") != 0:
            last_err = f"{srv}: code={resp.get('code') if isinstance(resp, dict) else resp}"
            continue
        items = resp.get("result") or []
        if not items:
            last_err = f"{srv}: empty result"
            continue
        # If all items failed with -704090001 (device not on this server), try next server
        if all(isinstance(it, dict) and it.get("code") == -704090001 for it in items):
            last_err = f"{srv}: -704090001"
            continue
        values: dict[tuple[int, int], Any] = {}
        errors: dict[tuple[int, int], int] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            try:
                key = (int(it["siid"]), int(it["piid"]))
            except Exception:
                continue
            code = int(it.get("code", -1))
            if code == 0:
                values[key] = it.get("value")
            else:
                errors[key] = code
        _remember_server(srv)
        return values, errors, srv

    raise RuntimeError(f"클라우드 캐시 조회 실패 ({last_err})")


def call_action(
    did: str,
    siid: int,
    aiid: int,
    in_params: list[Any],
    prefer_server: str | None = None,
) -> tuple[dict[str, Any], str]:
    conn, _ = get_cloud(prefer_server)
    if conn is None:
        raise RuntimeError("클라우드 세션이 없거나 만료되었습니다.")
    body = {"params": {"did": str(did), "siid": siid, "aiid": aiid, "in": list(in_params)}}
    payload = {"data": json.dumps(body, separators=(",", ":"))}
    last_err = ""
    for srv in _server_order(prefer_server):
        try:
            resp = conn.execute_api_call_encrypted(_base_url(srv) + "/miotspec/action", payload)
        except Exception as exc:
            last_err = f"{srv}: {exc}"
            continue
        if isinstance(resp, dict) and resp.get("code") == 0:
            res = resp.get("result")
            if isinstance(res, dict) and res.get("code") not in (None, 0):
                raise RuntimeError(f"기기 거부: {res}")
            _remember_server(srv)
            return resp, srv
        last_err = f"{srv}: {str(resp)[:160]}"
    invalidate_cloud()
    raise RuntimeError(f"클라우드 명령 실패 ({last_err})")


def _file_url(conn: Any, base: str, obj_name: str) -> str | None:
    for endpoint in ("get_interim_file_url_pro", "get_interim_file_url"):
        try:
            resp = conn.execute_api_call_encrypted(
                f"{base}/v2/home/{endpoint}",
                {"data": json.dumps({"obj_name": obj_name})},
            )
        except Exception:
            continue
        if isinstance(resp, dict):
            result = resp.get("result")
            if isinstance(result, str) and result.startswith("http"):
                return result
            if isinstance(result, dict) and isinstance(result.get("url"), str):
                return result["url"]
    return None


def download_map_file(obj_name: str, prefer_server: str | None = None, timeout: int = 30) -> tuple[bytes, str]:
    conn, _ = get_cloud(prefer_server)
    if conn is None:
        raise RuntimeError("클라우드 세션이 없습니다.")
    for srv in _server_order(prefer_server):
        url = _file_url(conn, _base_url(srv), obj_name)
        if not url:
            continue
        try:
            dl = requests.get(url, timeout=timeout)
            if dl.status_code == 200 and dl.content:
                return dl.content, srv
        except Exception:
            continue
    raise RuntimeError("KS3 지도 파일 다운로드 실패")


def login_interactive(force: bool = False) -> bool:
    xc = load_connector()
    conn = xc.PasswordXiaomiCloudConnector()
    if not force:
        sess = config.load_session()
        if sess:
            _apply_session(conn, sess)
            for srv in SERVERS:
                try:
                    resp = conn.get_dev_cnt(srv)
                    if isinstance(resp, dict) and resp.get("code") == 0:
                        return True
                except Exception:
                    continue
    if not conn.login():
        return False
    config.save_session(conn.__dict__)
    invalidate_cloud()
    return True


def discover_devices(conn: Any) -> dict[str, list[dict[str, str]]]:
    found: dict[str, list[dict[str, str]]] = {}
    for srv in SERVERS:
        homes: list[tuple[Any, Any]] = []
        seen: set[tuple[Any, Any]] = set()
        try:
            resp = conn.get_homes(srv)
            for h in ((resp or {}).get("result") or {}).get("homelist") or []:
                key = (h.get("id"), conn.userId)
                if key[0] is not None and key not in seen:
                    seen.add(key)
                    homes.append(key)
        except Exception:
            pass
        try:
            resp = conn.get_dev_cnt(srv)
            for h in (((resp or {}).get("result") or {}).get("share") or {}).get("share_family") or []:
                key = (h.get("home_id"), h.get("home_owner"))
                if key[0] is not None and key not in seen:
                    seen.add(key)
                    homes.append(key)
        except Exception:
            pass
        devices: list[dict[str, str]] = []
        for home_id, owner in homes:
            try:
                resp = conn.get_devices(srv, home_id, owner)
                items = ((resp or {}).get("result") or {}).get("device_info") or []
            except Exception:
                continue
            for item in items:
                if str(item.get("model", "")).lower() != MODEL:
                    continue
                devices.append({
                    "ip": str(item.get("localip") or "").strip(),
                    "token": str(item.get("token") or "").strip(),
                    "did": str(item.get("did") or "").strip(),
                    "name": str(item.get("name") or "").strip(),
                })
        if devices:
            found[srv] = devices
    return found


def setup_interactive() -> dict[str, str] | None:
    xc = load_connector()
    conn = xc.PasswordXiaomiCloudConnector()
    if not conn.login():
        print("클라우드 로그인에 실패했습니다.")
        return None
    config.save_session(conn.__dict__)
    invalidate_cloud()
    found = discover_devices(conn)
    if not found:
        print(f"로그인은 성공했지만 {MODEL} 기기를 찾지 못했습니다.")
        return None
    servers = list(found.keys())
    print("\n기기를 찾은 서버:")
    for srv in servers:
        print(f"  - {srv}: {len(found[srv])}대")
    default = servers[0] if len(servers) == 1 else ""
    lower_map = {s.lower(): s for s in servers}
    chosen = None
    while chosen is None:
        raw = input(f"서버 선택 [{default or ', '.join(servers)}]: ").strip().lower()
        if not raw and default:
            raw = default
        chosen = lower_map.get(raw)
    dev = found[chosen][0]
    if not dev["ip"] or not dev["token"] or not dev["did"]:
        print("기기의 IP/토큰/DID를 읽지 못했습니다.")
        return None
    return {"ip": dev["ip"], "token": dev["token"], "did": dev["did"], "server": chosen}
