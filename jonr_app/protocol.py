"""Pure protocol, KS3 map decoding, PNG rendering, and 4-point doorsill geometry.

All coordinates in KS3 map files live in the plugin's scene frame
(screenX = worldY, screenY = 800 - worldX).
"""
from __future__ import annotations

import base64
import json
import math
import struct
from collections import defaultdict
from typing import Any, Iterable

from PIL import Image

_CANVAS = 800.0
_TARGET_PX = 800

C_UNKNOWN = (0, 0, 0, 0)
C_WALL = (109, 125, 125)
C_FLOOR = (214, 228, 228)
C_ROOMS = [
    (191, 232, 228),
    (241, 229, 182),
    (197, 218, 246),
    (244, 205, 189),
]


def b64_bytes(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4))


def b64_text(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return b64_bytes(value).decode("utf-8", "replace")
    except Exception:
        return None


def _read_len_run(src: bytes, i: int, total: int) -> tuple[int, int]:
    while True:
        if i >= len(src):
            raise ValueError("lz4: truncated length extension")
        b = src[i]
        i += 1
        total += b
        if b != 255:
            return total, i


def lz4_block_decompress(src: bytes, expected: int) -> bytes:
    """Decode raw LZ4 block without frame header."""
    out = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            lit, i = _read_len_run(src, i, lit)
        if i + lit > n:
            raise ValueError("lz4: truncated literal run")
        out += src[i:i + lit]
        i += lit
        if i == n:
            break
        if i + 2 > n:
            raise ValueError("lz4: truncated match offset")
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise ValueError("lz4: out-of-range back offset")
        ml = token & 0x0F
        if ml == 15:
            ml, i = _read_len_run(src, i, ml)
        pos = len(out) - offset
        end = len(out) + ml + 4
        while len(out) < end:
            out.append(out[pos])
            pos += 1
    if len(out) < expected:
        raise ValueError(f"lz4: decoded {len(out)} < expected {expected}")
    return bytes(out[:expected])


# ---- Wall / Carpet / Doorsill codecs -----------------------------------------

def decode_wall_field(field: Any, leading: int = 2) -> list[dict[str, Any]]:
    """Decode base64 wall string `id,type[,pref],x1,y1,x2,y2,...;...`."""
    text = b64_text(field)
    if not text or not text.strip():
        return []
    out: list[dict[str, Any]] = []
    for seg in text.split(";"):
        parts = [p.strip() for p in seg.split(",") if p.strip() != ""]
        if len(parts) < leading + 4 or not parts[0].lstrip("-").isdigit():
            continue
        lead = leading
        if (len(parts) - lead) % 2 != 0:
            alt = 3 if lead == 2 else 2
            if (len(parts) - alt) % 2 == 0:
                lead = alt
        if len(parts) < lead + 4 or (len(parts) - lead) % 2 != 0:
            continue
        try:
            wid, wtype = int(parts[0]), int(parts[1])
            nums = [int(float(v)) for v in parts[lead:]]
        except ValueError:
            continue
        pts = [[nums[i], nums[i + 1]] for i in range(0, len(nums) - 1, 2)]
        if pts:
            entry: dict[str, Any] = {
                "id": wid,
                "type": wtype,
                "points": pts,
                "raw_point": ",".join(parts[lead:]),
            }
            if lead > 2:
                entry["pref"] = parts[2]
            out.append(entry)
    return out


def encode_wall_field(entries: list[dict[str, Any]], leading: int = 2) -> str:
    segs = []
    for entry in entries:
        nums = [str(int(v)) for p in entry["points"] for v in p]
        head = [str(entry["id"]), str(entry["type"])]
        if leading > 2:
            head.append(str(entry.get("pref", "0")))
        segs.append(",".join(head + nums))
    return base64.b64encode(";".join(segs).encode("utf-8")).decode("ascii")


def point_list_to_str(points: Iterable[Iterable[int | float]]) -> str:
    return ",".join(str(int(round(v))) for p in points for v in p)


def is_legacy_broken_doorsill(points: list[list[int]]) -> bool:
    """Detect 2-point doorsills zero-padded by firmware to `...,0,0,0,0`."""
    if len(points) < 4:
        return True
    return any(p[0] == 0 and p[1] == 0 for p in points[2:4])


def doorsill_thickness_units(dtype: int, resolution_cm: int = 5) -> int:
    """Official plugin extrusion height in scene units:
    type 1 (PushPull / 미닫이 문턱) = 10cm, type 2 (GateStone / 문지방) = 20cm.
    """
    cm = 10 if int(dtype) == 1 else 20
    res = max(1, int(resolution_cm or 5))
    return max(1, round(cm / res))


def doorsill_rect_from_segment(
    p0: Iterable[float],
    p1: Iterable[float],
    dtype: int = 2,
    resolution_cm: int = 5,
) -> list[list[int]]:
    """Compute exact 4-corner oriented rectangle matching VirtualDoorsill.onModClick."""
    x1, y1 = float(p0[0]), float(p0[1])
    x2, y2 = float(p1[0]), float(p1[1])
    angle = math.atan2(y2 - y1, x2 - x1)
    h = doorsill_thickness_units(dtype, resolution_cm)
    ox = -h * math.sin(angle)
    oy = h * math.cos(angle)
    return [
        [round(x1), round(y1)],
        [round(x2), round(y2)],
        [round(x2 + ox), round(y2 + oy)],
        [round(x1 + ox), round(y1 + oy)],
    ]


def rect_from_corners(x1: float, y1: float, x2: float, y2: float) -> list[list[int]]:
    xa, xb = sorted((round(x1), round(x2)))
    ya, yb = sorted((round(y1), round(y2)))
    return [[xa, ya], [xb, ya], [xb, yb], [xa, yb]]


def _rect_bounds(points: list[list[int | float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def rectangles_overlap(rect_a: list[list[int | float]], rect_b: list[list[int | float]]) -> bool:
    ax0, ay0, ax1, ay1 = _rect_bounds(rect_a)
    bx0, by0, bx1, by1 = _rect_bounds(rect_b)
    return not (ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0)


def are_carpets_non_overlapping(rects: list[list[list[int | float]]]) -> bool:
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            if rectangles_overlap(rects[i], rects[j]):
                return False
    return True


def next_available_id(used_ids: Iterable[int]) -> int:
    used = {int(x) for x in used_ids}
    candidate = 0
    while candidate in used:
        candidate += 1
    return candidate


def encode_zones(rects: list[list[int | float]]) -> list[int]:
    """Encode 1..10 zone rectangles into flat 8-integer rings per zone."""
    if not rects or len(rects) > 10:
        raise ValueError("구역은 1~10개까지 지정할 수 있습니다.")
    out: list[int] = []
    for r in rects:
        if len(r) != 4:
            raise ValueError("구역 좌표는 [x1, y1, x2, y2] 형식이어야 합니다.")
        x1, y1, x2, y2 = [int(round(v)) for v in r]
        xa, xb = sorted((x1, x2))
        ya, yb = sorted((y1, y2))
        out.extend([xa, ya, xb, ya, xb, yb, xa, yb])
    return out


# ---- Trace decoder (Douglas-Peucker simplification matching plugin) ----------

def _sq_seg_dist(p: list[float], p1: list[float], p2: list[float]) -> float:
    x, y = p1[0], p1[1]
    dx, dy = p2[0] - x, p2[1] - y
    if dx != 0 or dy != 0:
        t = ((p[0] - x) * dx + (p[1] - y) * dy) / (dx * dx + dy * dy)
        if t > 1:
            x, y = p2[0], p2[1]
        elif t > 0:
            x, y = x + dx * t, y + dy * t
    ex, ey = p[0] - x, p[1] - y
    return ex * ex + ey * ey


def _simplify_radial(points: list[list[float]], sq_tol: float) -> list[list[float]]:
    prev = points[0]
    out = [prev]
    pt = prev
    for pt in points[1:]:
        dx, dy = pt[0] - prev[0], pt[1] - prev[1]
        if dx * dx + dy * dy > sq_tol:
            out.append(pt)
            prev = pt
    if prev is not pt:
        out.append(pt)
    return out


def _simplify_dp_step(
    points: list[list[float]],
    first: int,
    last: int,
    sq_tol: float,
    simplified: list[list[float]],
) -> None:
    max_sq, idx = sq_tol, None
    for i in range(first + 1, last):
        sq = _sq_seg_dist(points[i], points[first], points[last])
        if sq > max_sq:
            idx, max_sq = i, sq
    if max_sq > sq_tol and idx is not None:
        if idx - first > 1:
            _simplify_dp_step(points, first, idx, sq_tol, simplified)
        simplified.append(points[idx])
        if last - idx > 1:
            _simplify_dp_step(points, idx, last, sq_tol, simplified)


def _simplify_ap(points: list[list[float]], tolerance: float = 0.8) -> list[list[float]]:
    if len(points) <= 2:
        return list(points)
    sq = tolerance * tolerance
    pts = _simplify_radial(points, sq)
    simplified = [pts[0]]
    _simplify_dp_step(pts, 0, len(pts) - 1, sq, simplified)
    simplified.append(pts[-1])
    return simplified


def decode_trace(field: Any) -> list[dict[str, Any]]:
    text = b64_text(field) if isinstance(field, str) else None
    if not text:
        return []
    try:
        obj = json.loads(text)
    except Exception:
        return []
    if not isinstance(obj, dict) or not obj.get("trace"):
        return []
    try:
        blob = lz4_block_decompress(b64_bytes(obj["trace"]), int(obj.get("lz4Len") or 0))
    except Exception:
        return []

    output: list[list[float]] = []
    gongzi: list[list[float]] = []
    dp_buf: list[list[float]] = []
    last_type = -1
    last_mode = 0
    segments: list[dict[str, Any]] = []

    def flush_dp() -> None:
        nonlocal output
        if dp_buf:
            output = output + _simplify_ap(dp_buf, 0.8)
            dp_buf.clear()

    def flush_gongzi() -> None:
        nonlocal output
        if gongzi:
            output = output + gongzi
            gongzi.clear()

    for i in range(0, len(blob) - len(blob) % 7, 7):
        x, y, _theta, attr = struct.unpack_from("<hhHB", blob, i)
        mode = attr & 0x07
        action_type = (attr >> 3) & 0x0F
        is_break = bool(attr & 0x80)
        if is_break:
            flush_dp()
            flush_gongzi()
            if len(output) > 1 and last_mode < 3:
                segments.append({"m": last_mode, "p": output})
            output = []
            last_type = -1
            continue
        pt = [float(x), float(y)]
        if action_type == 1:
            if action_type != last_type:
                flush_dp()
            gongzi.append(pt)
        else:
            if action_type != last_type:
                flush_gongzi()
            dp_buf.append(pt)
        last_type = action_type
        last_mode = mode

    flush_dp()
    flush_gongzi()
    if len(output) > 1 and last_mode < 3:
        segments.append({"m": last_mode, "p": output})
    return segments


# ---- KS3 Map Decoder & Renderer ---------------------------------------------

def _parse_pos(val: Any) -> dict[str, float]:
    if isinstance(val, str) and val.strip():
        try:
            val = json.loads(val)
        except Exception:
            return {}
    if isinstance(val, dict) and val.get("x") is not None and val.get("y") is not None:
        return {
            "x": float(val["x"]),
            "y": float(val["y"]),
            "a": float(val.get("a") or 0),
        }
    return {}


def decode_map_file(raw: bytes) -> dict[str, Any] | None:
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    fields = list(obj.get("fields") or [])[:9]
    meta_txt = b64_text(fields[0]) if fields else None
    if not meta_txt:
        return None
    try:
        meta = json.loads(meta_txt)
    except Exception:
        return None
    if not isinstance(meta, dict):
        return None
    try:
        w = int(meta["width"])
        h = int(meta["height"])
        x_min = int(meta.get("xMin") or 0)
        y_max = int(meta.get("yMax") or 0)
        lz4_len = int(meta.get("lz4Len") or 0)
        blob = meta.get("map")
    except (KeyError, TypeError, ValueError):
        return None
    if not blob or lz4_len <= 1 or w * h != lz4_len:
        return None
    try:
        raster = lz4_block_decompress(b64_bytes(blob), lz4_len)
    except Exception:
        return None

    walls = {
        "virtualWalls": decode_wall_field(fields[4] if len(fields) > 4 else None, 2),
        "mopWalls": decode_wall_field(fields[5] if len(fields) > 5 else None, 2),
        "carpet": decode_wall_field(fields[6] if len(fields) > 6 else None, 3),
        "thres": decode_wall_field(fields[7] if len(fields) > 7 else None, 2),
    }
    carpet_prefer = fields[8] if len(fields) > 8 and isinstance(fields[8], list) else []
    pos = _parse_pos(fields[2] if len(fields) > 2 else None)
    if pos and pos["x"] == 0.0 and pos["y"] == 0.0:
        pos = {}

    return {
        "map_id": obj.get("mapId"),
        "raster": raster,
        "width": w,
        "height": h,
        "x_min": x_min,
        "y_max": y_max,
        "resolution": int(meta.get("resolution") or 5),
        "walls": walls,
        "carpet_prefer": carpet_prefer,
        "charge": _parse_pos(meta.get("chargePos")),
        "pos": pos or None,
        "trace": decode_trace(fields[1] if len(fields) > 1 else None),
    }


def decode_live(raw: bytes) -> dict[str, Any] | None:
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    fields = list(obj.get("fields") or [])
    meta = {}
    if fields and isinstance(fields[0], str):
        txt = b64_text(fields[0])
        if txt:
            try:
                meta = json.loads(txt)
            except Exception:
                meta = {}
    pos = _parse_pos(fields[2] if len(fields) > 2 else None)
    if pos and pos["x"] == 0.0 and pos["y"] == 0.0:
        pos = {}
    return {
        "map_id": obj.get("mapId"),
        "charge": _parse_pos(meta.get("chargePos") if isinstance(meta, dict) else None),
        "pos": pos or None,
        "trace": decode_trace(fields[1] if len(fields) > 1 else None),
    }


def render_scale(w: int, h: int) -> int:
    return max(2, min(8, round(_TARGET_PX / max(w, h, 1))))


def render_map_png(data: dict[str, Any], scale: int | None = None) -> tuple[Image.Image, dict[str, Any]]:
    w, h = data["width"], data["height"]
    k = scale or render_scale(w, h)
    pad = max(40, int(max(w, h) * k * 0.25))
    ox, oy = pad, pad
    rast = data["raster"]
    colors = []
    for row in range(h - 1, -1, -1):
        for v in rast[row * w:(row + 1) * w]:
            if v == 1:
                colors.append(C_WALL)
            elif v == 2:
                colors.append(C_FLOOR)
            elif v >= 3:
                colors.append(C_ROOMS[(v - 3) % len(C_ROOMS)])
            else:
                colors.append(C_UNKNOWN)
    base = Image.new("RGBA", (w, h))
    base.putdata(colors)
    scaled = base.resize((w * k, h * k), Image.NEAREST)
    img = Image.new("RGBA", (w * k + pad * 2, h * k + pad * 2), C_UNKNOWN)
    img.paste(scaled, (ox, oy))
    meta = {
        "scale": k,
        "width": w,
        "height": h,
        "x_min": data["x_min"],
        "y_max": data["y_max"],
        "resolution": data.get("resolution", 5),
        "ox": ox,
        "oy": oy,
        "pad": pad,
        "map_id": data["map_id"],
        "img_w": w * k + pad * 2,
        "img_h": h * k + pad * 2,
    }
    return img, meta


def scene_to_px(sx: float, sy: float, meta: dict[str, Any]) -> list[float]:
    k = meta["scale"]
    ox = meta.get("ox", 0)
    oy = meta.get("oy", 0)
    col = sx - meta["y_max"]
    row_top = (meta["height"] - 1) - ((_CANVAS - sy) - meta["x_min"])
    return [col * k + k / 2.0 + ox, row_top * k + k / 2.0 + oy]


def px_to_scene(px: float, py: float, meta: dict[str, Any]) -> tuple[float, float]:
    k = meta["scale"]
    ox = meta.get("ox", 0)
    oy = meta.get("oy", 0)
    col = (px - ox - k / 2.0) / k
    row_top = (py - oy - k / 2.0) / k
    sx = col + meta["y_max"]
    sy = _CANVAS - meta["x_min"] - (meta["height"] - 1) + row_top
    return sx, sy


def pos_to_px(pos: dict[str, Any] | None, meta: dict[str, Any]) -> dict[str, float] | None:
    if not pos or pos.get("x") is None:
        return None
    px, py = scene_to_px(float(pos["x"]), float(pos["y"]), meta)
    return {"x": px, "y": py, "a": float(pos.get("a") or 0)}


def trace_to_px(trace: list[dict[str, Any]] | None, meta: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for seg in trace or []:
        pts = [scene_to_px(x, y, meta) for x, y in seg.get("p", [])]
        if len(pts) > 1:
            out.append({"m": seg.get("m", 0), "p": pts})
    return out


def room_geometries(data: dict[str, Any], meta: dict[str, Any], areas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    w, h = data["width"], data["height"]
    rast = data["raster"]
    cells: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for r in range(h):
        for c in range(w):
            v = rast[(h - 1 - r) * w + c]
            if v >= 3:
                cells[v].append((c, r))
    by_rid: dict[int, dict[str, Any]] = {}
    for a in areas or []:
        if isinstance(a, dict) and a.get("room_id") is not None:
            try:
                by_rid[int(a["room_id"])] = a
            except (TypeError, ValueError):
                continue

    k = meta["scale"]
    ox = meta.get("ox", 0)
    oy = meta.get("oy", 0)
    out = []
    for v, cs in cells.items():
        rid = v if v in by_rid else (v - 2 if (v - 2) in by_rid else None)
        a = by_rid.get(rid, {}) if rid is not None else {}
        xs = [c for c, _ in cs]
        ys = [r for _, r in cs]
        rows: dict[int, list[int]] = {}
        for c, r in cs:
            rows.setdefault(r, []).append(c)
        spans = []
        for r, cols in rows.items():
            cols.sort()
            start = prev = cols[0]
            for c in cols[1:]:
                if c == prev + 1:
                    prev = c
                    continue
                spans.append([r * k + oy, start * k + ox, (prev + 1) * k + ox])
                start = prev = c
            spans.append([r * k + oy, start * k + ox, (prev + 1) * k + ox])
        default_name = f"방 {a.get('id')}" if a.get("id") is not None else f"방 {rid}"
        out.append({
            "raster_id": v,
            "room_id": rid,
            "name": a.get("name") or default_name,
            "bbox": [min(xs) * k + ox, min(ys) * k + oy, (max(xs) + 1) * k + ox, (max(ys) + 1) * k + oy],
            "spans": spans,
        })
    out.sort(key=lambda x: (x["room_id"] is None, x["room_id"] or 0))
    return out


def walls_for_frontend(data: dict[str, Any], meta: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    prefs: dict[int, dict[str, int]] = {}
    for p in data.get("carpet_prefer") or []:
        try:
            prefs[int(p.get("id"))] = {
                "prefer": int(p.get("prefer") or 0),
                "boost": int(p.get("boost") or 0),
                "twice": int(p.get("twice") or 0),
                "first": int(p.get("first") or 0),
            }
        except Exception:
            continue

    res_cm = int(data.get("resolution") or 5)
    for key in ("virtualWalls", "mopWalls", "carpet", "thres"):
        lst = []
        for e in data["walls"].get(key, []):
            raw_pts = e["points"]
            if key == "thres":
                broken = is_legacy_broken_doorsill(raw_pts)
                baseline = raw_pts[:2]
                rect_scene = (
                    doorsill_rect_from_segment(baseline[0], baseline[1], e["type"], res_cm)
                    if broken
                    else raw_pts[:4]
                )
                lst.append({
                    "id": e["id"],
                    "type": e["type"],
                    "pts": [scene_to_px(x, y, meta) for x, y in rect_scene],
                    "baseline": [scene_to_px(x, y, meta) for x, y in baseline],
                    "raw_points": raw_pts,
                    "legacy_broken": broken,
                })
                continue

            pts = [scene_to_px(x, y, meta) for x, y in raw_pts]
            item: dict[str, Any] = {
                "id": e["id"],
                "type": e["type"],
                "pts": pts,
                "raw_points": raw_pts,
            }
            if key == "carpet" and int(e["id"]) in prefs:
                item["prefer"] = prefs[int(e["id"])]
            lst.append(item)
        out[key] = lst
    return out
