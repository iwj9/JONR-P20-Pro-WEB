"""Orchestrator service for JONR P20 Pro: zero-spam telemetry, map, walls, and actions."""
from __future__ import annotations

import io
import json
import threading
import time
from typing import Any

from . import cloud, config, protocol as proto
from .local_miio import SafeLocalMiio
from .spec import (
    ACTION_SPEC,
    ACTIVE_MOVING_STATUSES,
    ACTIVE_STATION_TOKENS,
    CLOUD_CACHE_PROPS,
    CONSUMABLE_KO,
    ERROR_CODES_KO,
    MESSAGE_CODES_KO,
    POST_CLEAN_STATION_TOKENS,
    ROBOT_STATUS_KO,
    SAFE_LOCAL_CONFIG_PROPS,
    SETTING_SPEC,
    STATION_TOKENS,
    STATUS_KO,
    TASK_STATUS_CODES,
)

WALL_SPEC = {
    "thres": (54, 2, "carpetlist"),
    "carpet": (54, 1, "carpetlist"),
    "virtual": (5, 1, "virtuaList"),
    "mop": (5, 2, "virtuaList"),
}


class VacuumService:
    """Coordinates Xiaomi Cloud cache, safe local miIO, and KS3 map rendering."""

    def __init__(self, cloud_mod=cloud, local_factory=SafeLocalMiio):
        self._cloud = cloud_mod
        self._local_factory = local_factory
        self._lock = threading.RLock()
        self._dev_cache: tuple[tuple[str, str, str], SafeLocalMiio] | None = None
        self._config_cache: dict[tuple[int, int], Any] = {}
        self._map_cache: dict[str, Any] = {}
        self._infos_cache: dict[str, Any] = {"ts": 0.0, "list": []}

    def _cfg(self) -> dict[str, Any]:
        return config.load_config()

    def _did(self) -> str:
        did = str(self._cfg().get("did") or "").strip()
        if not did:
            raise RuntimeError("DID가 설정되지 않았습니다. 설정에서 DID를 입력하거나 setup_cli.py를 실행하세요.")
        return did

    def _prefer_server(self) -> str | None:
        srv = str(self._cfg().get("server") or "").strip()
        return srv or self._map_cache.get("srv")

    def _local(self) -> SafeLocalMiio:
        cfg = self._cfg()
        ip = str(cfg.get("ip") or "").strip()
        token = str(cfg.get("token") or "").strip()
        did = str(cfg.get("did") or "").strip()
        if not ip or not token:
            raise RuntimeError("로봇 IP/토큰이 설정되지 않았습니다.")
        key = (ip, token, did)
        with self._lock:
            if self._dev_cache is None or self._dev_cache[0] != key:
                self._dev_cache = (key, self._local_factory(ip, token, did))
            return self._dev_cache[1]

    def reset_caches(self) -> None:
        with self._lock:
            self._dev_cache = None
            self._config_cache.clear()
            self._map_cache.clear()
            self._infos_cache = {"ts": 0.0, "list": []}

    # ---- Status (Zero-Spam Architecture) ------------------------------------

    def get_status(self, force_local_config: bool = False) -> dict[str, Any]:
        """Fetch device status purely from Xiaomi Cloud cache (`datasource=3`).

        Any static config properties absent from cloud cache (`-704220043`) are
        read once via `SafeLocalMiio.get_safe_properties` (which strictly blocks
        17.32 and 17.36) and cached in memory.
        """
        did = self._did()
        values, _errors, srv = self._cloud.get_properties_cached(
            did, CLOUD_CACHE_PROPS, prefer_server=self._prefer_server()
        )

        # Backfill only missing safe config props once (or when explicitly requested)
        missing_safe = [
            p for p in SAFE_LOCAL_CONFIG_PROPS
            if p not in values and (force_local_config or p not in self._config_cache)
        ]
        # StationWorking(18) may omit 17.49 robot_status from cloud cache; safe to read locally
        if values.get((2, 2)) == 18 and not values.get((17, 49)):
            missing_safe.append((17, 49))

        if missing_safe:
            try:
                local_vals = self._local().get_safe_properties(missing_safe)
                with self._lock:
                    for p in missing_safe:
                        self._config_cache[p] = local_vals.get(p)
            except Exception:
                pass

        with self._lock:
            merged = dict(self._config_cache)
        merged.update(values)

        st_code = merged.get((2, 2))
        robot_status = merged.get((17, 49))
        mode = merged.get((17, 10))
        task = merged.get((17, 9))
        targets = merged.get((17, 34))
        err_code = merged.get((17, 35))
        station_err = merged.get((17, 79))
        msg_code = merged.get((17, 36))

        consumables = self._parse_consumables(merged.get((17, 32)))
        alerts = self._build_alerts(err_code, station_err, msg_code, consumables)
        has_active_task = self._compute_active_task(st_code, robot_status, task, targets)
        is_moving = isinstance(st_code, int) and st_code in ACTIVE_MOVING_STATUSES

        clean_sec = merged.get((17, 26))
        clean_min = round(clean_sec / 60.0, 1) if isinstance(clean_sec, (int, float)) else None

        return {
            "telemetry_source": "cloud_cache",
            "server": srv,
            "fw": merged.get((1, 4)),
            "status_code": st_code,
            "status_name": self._status_text(st_code, mode, robot_status),
            "robot_status": robot_status,
            "battery": merged.get((16, 1)),
            "task": task,
            "task_targets": targets,
            "has_active_task": has_active_task,
            "is_moving": is_moving,
            "clean_time_min": clean_min,
            "clean_area_m2": merged.get((17, 27)),
            "error": err_code,
            "station_error": station_err,
            "message": msg_code,
            "alerts": alerts,
            "consumables": consumables,
            "mode": mode,
            "fan": merged.get((17, 13)),
            "water": merged.get((17, 12)),
            "count": merged.get((17, 14)),
            "route": merged.get((17, 65)),
            "volume": merged.get((17, 15)),
            "language": merged.get((17, 25)),
            "child_lock": merged.get((17, 6)),
            "disturb": merged.get((17, 1)),
            "disturb_time": merged.get((17, 19)),
            "break_clean": merged.get((17, 2)),
            "mop_augment": merged.get((17, 43)),
            "carpet_prefer": merged.get((17, 11)),
            "carpet_boost": merged.get((17, 7)),
            "carpet_twice": merged.get((17, 74)),
            "carpet_first": merged.get((17, 75)),
            "drying": merged.get((17, 21)),
            "drying_time": merged.get((17, 22)),
            "mop_wash_freq": merged.get((17, 23)),
            "dust_collection": merged.get((17, 20)),
        }

    @staticmethod
    def _parse_consumables(raw: Any) -> list[dict[str, Any]]:
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                return []
        if not isinstance(raw, list):
            return []
        out = []
        for it in raw:
            if not isinstance(it, dict) or not it.get("type"):
                continue
            ctype = str(it["type"])
            used = max(0, min(100, int(it.get("used") or 0)))
            out.append({
                "type": ctype,
                "label": CONSUMABLE_KO.get(ctype, ctype),
                "used": used,
                "remain": 100 - used,
                "mode": int(it.get("mode") or 0),
            })
        return out

    @staticmethod
    def _build_alerts(
        err_code: Any,
        station_err: Any,
        msg_code: Any,
        consumables: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        if isinstance(err_code, int) and err_code > 0:
            alerts.append({
                "level": "error",
                "code": err_code,
                "text": ERROR_CODES_KO.get(err_code, f"로봇 오류 (코드 {err_code})"),
            })
        if isinstance(station_err, int) and station_err > 0 and station_err != err_code:
            alerts.append({
                "level": "error",
                "code": station_err,
                "text": ERROR_CODES_KO.get(station_err, f"스테이션 오류 (코드 {station_err})"),
            })
        if isinstance(msg_code, int) and msg_code in MESSAGE_CODES_KO:
            alerts.append({
                "level": "warning" if msg_code >= 2000 else "info",
                "code": msg_code,
                "text": MESSAGE_CODES_KO[msg_code],
            })
        for c in consumables:
            if c["remain"] <= 10:
                alerts.append({
                    "level": "warning",
                    "code": c["type"],
                    "text": f"{c['label']} 수명이 {c['remain']}% 남았습니다.",
                })
        return alerts

    @staticmethod
    def _compute_active_task(st_code: Any, robot_status: Any, task: Any, targets: Any) -> bool:
        if robot_status in POST_CLEAN_STATION_TOKENS:
            return False
        if st_code in TASK_STATUS_CODES:
            return True
        if st_code == 18 and robot_status in ACTIVE_STATION_TOKENS:
            return True
        has_targets = (
            len(targets) > 0 if isinstance(targets, list)
            else bool(targets and str(targets).strip() not in ("", "[]"))
        )
        try:
            t_num = int(task)
        except (TypeError, ValueError):
            t_num = 0
        return has_targets and (2 <= t_num <= 18) and st_code not in (1, 9, 13)

    @staticmethod
    def _status_text(st_code: Any, mode: Any, robot_status: Any) -> str:
        if isinstance(robot_status, str) and robot_status in STATION_TOKENS:
            return ROBOT_STATUS_KO.get(robot_status, "스테이션 동작 중")
        if st_code in (2, 4, 5, 7):
            mode_names = {0: "흡입+물걸레 중", 1: "흡입 중", 2: "물걸레 중", 3: "흡입 후 물걸레 중"}
            return mode_names.get(mode, "청소 중")
        if isinstance(robot_status, str) and robot_status in ROBOT_STATUS_KO:
            return ROBOT_STATUS_KO[robot_status]
        return STATUS_KO.get(st_code, "알 수 없음") if isinstance(st_code, int) else "연결 대기"

    # ---- Map & Live Position ------------------------------------------------

    def _action_out_string(self, siid: int, aiid: int) -> str:
        """Call map-object action locally first, falling back to cloud."""
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                res = self._local().call_action(siid, aiid)
                out = (res.get("out") if isinstance(res, dict) else res) or []
                for it in out:
                    val = it.get("value") if isinstance(it, dict) else it
                    if isinstance(val, str) and val.strip():
                        return val.strip()
            except Exception as exc:
                last_err = exc
                if attempt == 0:
                    time.sleep(0.8)
        # Fallback to cloud action
        try:
            resp, _ = self._cloud.call_action(self._did(), siid, aiid, [], prefer_server=self._prefer_server())
            res = resp.get("result") or {}
            out = (res.get("out") if isinstance(res, dict) else res) or []
            for it in out:
                val = it.get("value") if isinstance(it, dict) else it
                if isinstance(val, str) and val.strip():
                    return val.strip()
        except Exception as exc:
            last_err = exc
        raise RuntimeError(f"지도 정보 조회 실패 ({siid}.{aiid}): {last_err}")

    def _fetch_map_infos(self, force: bool = False) -> list[dict[str, Any]]:
        now = time.time()
        if not force and self._infos_cache["list"] and (now - self._infos_cache["ts"]) < 30.0:
            return self._infos_cache["list"]
        try:
            obj_name = self._action_out_string(17, 13)
            raw, _srv = self._cloud.download_map_file(obj_name, prefer_server=self._prefer_server())
            parsed = json.loads(raw.decode("utf-8", "replace"))
            if isinstance(parsed, list):
                self._infos_cache = {"ts": now, "list": parsed}
                return parsed
        except Exception:
            pass
        return self._infos_cache["list"]

    def get_map(self, refresh: bool = False) -> dict[str, Any]:
        with self._lock:
            if not refresh and self._map_cache.get("png"):
                return self._map_cache

        obj_name = self._action_out_string(17, 12)
        raw, srv = self._cloud.download_map_file(obj_name, prefer_server=self._prefer_server())
        data = proto.decode_map_file(raw)
        if data is None:
            raise RuntimeError("지도 파일 디코딩 실패")
        img, meta = proto.render_map_png(data)
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        infos = self._fetch_map_infos(force=refresh)
        areas: list[dict[str, Any]] = []
        for ent in infos:
            if isinstance(ent, dict) and ent.get("mapId") == meta["map_id"]:
                a = ent.get("areas")
                if isinstance(a, str):
                    try:
                        a = json.loads(a)
                    except Exception:
                        a = []
                if isinstance(a, list):
                    areas = a
                break

        entry = {
            "png": buf.getvalue(),
            "meta": meta,
            "data": data,
            "obj": obj_name,
            "srv": srv,
            "areas": areas,
            "charge_px": proto.pos_to_px(data.get("charge"), meta),
            "walls_px": proto.walls_for_frontend(data, meta),
            "rooms": proto.room_geometries(data, meta, areas),
        }
        with self._lock:
            self._map_cache = entry
        return entry

    def get_live_map(self) -> dict[str, Any]:
        m = self.get_map(refresh=False)
        meta = m["meta"]
        obj_name = self._action_out_string(17, 12)
        raw, _srv = self._cloud.download_map_file(obj_name, prefer_server=self._prefer_server())
        live = proto.decode_live(raw)
        if live is None:
            raise RuntimeError("실시간 지도 파싱 실패")
        pos = proto.pos_to_px(live.get("pos"), meta)
        docked = False
        if pos is None:
            dock = proto.pos_to_px(live.get("charge") or m["data"].get("charge"), meta)
            if dock:
                pos = {"x": dock["x"], "y": dock["y"], "a": 0.0}
                docked = True
        trace = proto.trace_to_px(live.get("trace"), meta)
        return {"pos": pos, "docked": docked, "trace": trace}

    def list_maps(self) -> dict[str, Any]:
        infos = self._fetch_map_infos(force=True)
        maps = [
            {"mapId": e.get("mapId"), "name": e.get("name"), "status": e.get("status")}
            for e in infos if isinstance(e, dict)
        ]
        cur_id = None
        if self._map_cache.get("meta"):
            try:
                cur_id = int(self._map_cache["meta"]["map_id"])
            except (TypeError, ValueError):
                pass
        saved_ids = {int(m["mapId"]) for m in maps if m.get("mapId") is not None}
        if cur_id is not None and cur_id not in saved_ids:
            maps.append({"mapId": cur_id, "name": "새로운 지도 (임시)", "status": 1, "temporary": True})
        return {"maps": maps, "current": cur_id}

    def switch_map(self, map_id: int) -> dict[str, Any]:
        did = self._did()
        self._cloud.call_action(did, 17, 9, [int(map_id)], prefer_server=self._prefer_server())
        time.sleep(2.5)
        with self._lock:
            self._map_cache.clear()
        m = self.get_map(refresh=True)
        return {"map_id": m["meta"]["map_id"]}

    # ---- Cleaning Actions & Settings ----------------------------------------

    def run_action(self, name: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        name = name.lower().strip()
        did = self._did()
        if name == "room":
            ids = [int(x) for x in (payload.get("room_ids") or [])]
            if not ids:
                raise ValueError("청소할 방을 선택하세요.")
            params = [3, json.dumps(ids, separators=(",", ":"))]
            _, srv = self._cloud.call_action(did, 17, 1, params, prefer_server=self._prefer_server())
            return {"transport": "cloud", "server": srv, "room_ids": ids}
        if name == "zone":
            rects = payload.get("rects") or ([payload["rect"]] if payload.get("rect") else [])
            ring = proto.encode_zones(rects)
            params = [4, json.dumps(ring, separators=(",", ":"))]
            _, srv = self._cloud.call_action(did, 17, 1, params, prefer_server=self._prefer_server())
            return {"transport": "cloud", "server": srv, "count": len(rects)}
        if name not in ACTION_SPEC:
            raise ValueError(f"알 수 없는 동작: {name}")
        siid, aiid, params = ACTION_SPEC[name]
        _, srv = self._cloud.call_action(did, siid, aiid, list(params), prefer_server=self._prefer_server())
        return {"transport": "cloud", "server": srv}

    def update_setting(self, key: str, value: Any) -> dict[str, Any]:
        key = key.lower().strip()
        did = self._did()
        if key == "disturb_time":
            d = value if isinstance(value, dict) else {
                "startHour": int(value[0]),
                "startMin": int(value[1]),
                "endHour": int(value[2]),
                "endMin": int(value[3]),
                "notDust": int(value[4]),
                "notDry": int(value[5]),
            }
            js = json.dumps(d, separators=(",", ":"))
            _, srv = self._cloud.call_action(did, 17, 30, [js], prefer_server=self._prefer_server())
            with self._lock:
                self._config_cache[(17, 19)] = js
            return {"transport": "cloud", "server": srv}

        if key == "language":
            js = json.dumps({"language": int(value)}, separators=(",", ":"))
            _, srv = self._cloud.call_action(did, 17, 21, [js], prefer_server=self._prefer_server())
            with self._lock:
                self._config_cache[(17, 25)] = int(value)
            return {"transport": "cloud", "server": srv}

        if key not in SETTING_SPEC:
            raise ValueError(f"알 수 없는 설정: {key}")
        siid, aiid, typ, prop_coord = SETTING_SPEC[key]
        cast_val = bool(value) if typ is bool else int(value)
        _, srv = self._cloud.call_action(did, siid, aiid, [cast_val], prefer_server=self._prefer_server())
        with self._lock:
            self._config_cache[prop_coord] = cast_val
        return {"transport": "cloud", "server": srv}

    # ---- Walls, Carpets & 4-Point Doorsills ---------------------------------

    def _encode_wall_points(self, kind: str, entry: dict[str, Any], resolution_cm: int) -> str:
        if kind == "thres":
            dtype = int(entry.get("type", 2))
            if dtype not in (1, 2):
                raise ValueError("문턱 type은 1(미닫이 10cm) 또는 2(문지방 20cm)여야 합니다.")
            pts = entry.get("points")
            if isinstance(pts, list) and len(pts) == 4:
                rect4 = [[round(p[0]), round(p[1])] for p in pts]
            elif entry.get("shape") == "rect" and isinstance(entry.get("pts"), list) and len(entry["pts"]) == 4:
                x1, y1, x2, y2 = [float(v) for v in entry["pts"]]
                rect4 = proto.rect_from_corners(x1, y1, x2, y2)
            elif "a" in entry and "b" in entry:
                rect4 = proto.doorsill_rect_from_segment(entry["a"], entry["b"], dtype, resolution_cm)
            elif "pts" in entry and len(entry["pts"]) == 4:
                x1, y1, x2, y2 = entry["pts"]
                rect4 = proto.doorsill_rect_from_segment([x1, y1], [x2, y2], dtype, resolution_cm)
            else:
                raise ValueError("문턱 좌표가 올바르지 않습니다.")
            return proto.point_list_to_str(rect4)

        if kind in ("carpet", "mop"):
            pts = entry.get("points")
            if isinstance(pts, list) and len(pts) == 4:
                rect4 = [[round(p[0]), round(p[1])] for p in pts]
            else:
                x1, y1, x2, y2 = [float(v) for v in entry["pts"]]
                rect4 = proto.rect_from_corners(x1, y1, x2, y2)
            return proto.point_list_to_str(rect4)

        if kind == "virtual":
            wtype = int(entry.get("type", 1))
            if wtype == 2:
                pts = entry.get("points")
                if isinstance(pts, list) and len(pts) == 4:
                    rect4 = [[round(p[0]), round(p[1])] for p in pts]
                else:
                    x1, y1, x2, y2 = [float(v) for v in entry["pts"]]
                    rect4 = proto.rect_from_corners(x1, y1, x2, y2)
                return proto.point_list_to_str(rect4)
            # type 1: 2-point virtual wall line
            if "a" in entry and "b" in entry:
                x1, y1 = entry["a"]
                x2, y2 = entry["b"]
            else:
                x1, y1, x2, y2 = entry["pts"][:4]
            return f"{round(x1)},{round(y1)},{round(x2)},{round(y2)}"

        raise ValueError(f"알 수 없는 영역 종류: {kind}")

    def save_walls(
        self,
        kind: str,
        adds: list[dict[str, Any]] | None = None,
        updates: list[dict[str, Any]] | None = None,
        deletes: list[Any] | None = None,
        wait_sec: float = 4.0,
    ) -> dict[str, Any]:
        if kind not in WALL_SPEC:
            raise ValueError(f"지원하지 않는 영역 종류: {kind}")
        adds = adds or []
        updates = updates or []
        deletes = deletes or []
        if not (adds or updates or deletes):
            raise ValueError("변경 사항이 없습니다.")

        m = self.get_map(refresh=False)
        data = m["data"]
        mid = data["map_id"]
        res_cm = int(data.get("resolution") or 5)
        aiid, mode, payload_key = WALL_SPEC[kind]

        data_key = {"thres": "thres", "carpet": "carpet", "virtual": "virtualWalls", "mop": "mopWalls"}[kind]
        existing = list(data["walls"].get(data_key, []))
        cur_by_id = {int(e["id"]): e for e in existing}

        # Enforce plugin count limits & carpet non-overlap
        del_ids = {int(d["id"] if isinstance(d, dict) else d) for d in deletes}
        upd_by_id = {int(u["id"]): u for u in updates}

        if kind == "thres":
            final_count = len([e for e in existing if int(e["id"]) not in del_ids]) + len(adds)
            if final_count > 10:
                raise ValueError("문턱은 최대 10개까지 등록할 수 있습니다.")

        if kind == "carpet":
            final_rects: list[list[list[int]]] = []
            for e in existing:
                eid = int(e["id"])
                if eid in del_ids:
                    continue
                if eid in upd_by_id:
                    u = upd_by_id[eid]
                    pts = u.get("points") or proto.rect_from_corners(*u["pts"][:4])
                    final_rects.append([[round(p[0]), round(p[1])] for p in pts])
                else:
                    final_rects.append(e["points"])
            for a in adds:
                pts = a.get("points") or proto.rect_from_corners(*a["pts"][:4])
                final_rects.append([[round(p[0]), round(p[1])] for p in pts])
            if len(final_rects) > 20:
                raise ValueError("카펫은 최대 20개까지 등록할 수 있습니다.")
            if not proto.are_carpets_non_overlapping(final_rects):
                raise ValueError("카펫 영역은 서로 겹칠 수 없습니다.")

        used_ids = [int(e["id"]) for e in existing]
        items: list[dict[str, Any]] = []

        for a in adds:
            aid = proto.next_available_id(used_ids)
            used_ids.append(aid)
            wtype = 1 if kind == "carpet" else int(a.get("type", 2 if kind == "thres" else 1))
            items.append({
                "type": wtype,
                "mapId": mid,
                "mode": mode,
                "action": "add",
                "isActive": True,
                "aid": aid,
                "point": self._encode_wall_points(kind, {**a, "type": wtype}, res_cm),
            })

        for u in updates:
            tid = int(u["id"])
            ref = cur_by_id.get(tid, {})
            wtype = 1 if kind == "carpet" else int(u.get("type", ref.get("type", 2)))
            items.append({
                "id": tid,
                "type": wtype,
                "mapId": mid,
                "mode": mode,
                "action": "mod",
                "isActive": True,
                "point": self._encode_wall_points(kind, {**u, "type": wtype}, res_cm),
            })

        for d in deletes:
            tid = int(d["id"] if isinstance(d, dict) else d)
            ref = cur_by_id.get(tid, {})
            raw_pt = ref.get("raw_point") or proto.point_list_to_str(ref.get("points") or [[0, 0], [0, 0]])
            items.append({
                "id": tid,
                "type": int(ref.get("type", 1)),
                "mapId": mid,
                "mode": mode,
                "action": "del",
                "isActive": True,
                "point": raw_pt,
            })

        did = self._did()
        total = (len(items) + 4) // 5
        for i in range(0, len(items), 5):
            chunk = items[i:i + 5]
            wrapper = json.dumps({"index": i // 5, "total": total, payload_key: chunk}, separators=(",", ":"))
            self._cloud.call_action(did, 17, aiid, [wrapper], prefer_server=self._prefer_server())
            if total > 1 and i + 5 < len(items):
                time.sleep(0.5)

        if wait_sec > 0:
            time.sleep(wait_sec)
        m2 = self.get_map(refresh=True)
        return {
            "sent": len(items),
            "kind": kind,
            "walls": m2["data"]["walls"].get(data_key, []),
            "walls_px": m2["walls_px"].get(data_key, []),
        }

    def save_carpet_preferences(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        if not items:
            raise ValueError("변경할 카펫 전략이 없습니다.")
        m = self.get_map(refresh=False)
        mid = m["meta"]["map_id"]
        valid_ids = {int(e["id"]) for e in m["data"]["walls"].get("carpet", [])}
        did = self._did()
        applied = 0
        errors: list[str] = []
        for it in items:
            cid = it.get("id")
            try:
                cid_int = int(cid)
                if cid_int not in valid_ids:
                    raise ValueError(f"카펫 #{cid_int}을 찾을 수 없습니다.")
                custom = bool(it.get("custom"))
                prefer = int(it.get("prefer") or 0)
                if prefer not in (0, 1, 2, 3):
                    raise ValueError("prefer 값이 올바르지 않습니다.")
                boost = bool(it.get("boost")) if prefer == 0 else False
                twice = bool(it.get("twice")) if prefer == 0 else False
                first = bool(it.get("first")) if prefer == 0 else False
                payload = {
                    "id": cid_int,
                    "mapid": mid,
                    "action": 0 if custom else 1,
                    "prefer": prefer,
                    "boost": int(boost),
                    "twice": int(twice),
                    "first": int(first),
                }
                self._cloud.call_action(did, 17, 57, [payload], prefer_server=self._prefer_server())
                applied += 1
            except Exception as exc:
                errors.append(f"#{cid}: {exc}")
        if applied:
            with self._lock:
                self._map_cache.clear()
        return {"ok": not errors, "applied": applied, "errors": errors}

    # ---- Consumables (Zero-Spam) --------------------------------------------

    def get_consumables(self) -> list[dict[str, Any]]:
        did = self._did()
        values, _, _ = self._cloud.get_properties_cached(
            did, [(17, 32)], prefer_server=self._prefer_server()
        )
        return self._parse_consumables(values.get((17, 32)))

    def reset_consumable(self, ctype: str) -> dict[str, Any]:
        ctype = str(ctype or "").strip()
        if not ctype:
            raise ValueError("소모품 type이 필요합니다.")
        did = self._did()
        _, srv = self._cloud.call_action(did, 17, 20, [ctype], prefer_server=self._prefer_server())
        return {"transport": "cloud", "server": srv}
