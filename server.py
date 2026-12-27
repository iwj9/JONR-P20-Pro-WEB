"""JONR P20 Pro Desktop Web Controller — Flask Backend."""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import webbrowser
from flask import Flask, Response, abort, jsonify, request, send_from_directory

from jonr_app import cloud, config
from jonr_app.local_miio import SafeLocalMiio
from jonr_app.service import VacuumService
from jonr_app.spec import MODEL


def create_app(service: VacuumService | None = None, port: int = 5050) -> Flask:
    web_dir = str(config.WEB_DIR)
    app = Flask(__name__, static_folder=web_dir, static_url_path="/static")
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    svc = service or VacuumService()

    allowed_hosts = {
        f"127.0.0.1:{port}", f"localhost:{port}",
        "127.0.0.1", "localhost",
    }
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    @app.before_request
    def _security_guard():
        if request.host not in allowed_hosts:
            abort(403)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and origin not in allowed_origins:
                abort(403)
            if request.headers.get("Sec-Fetch-Site") == "cross-site":
                abort(403)
            if request.headers.get("X-Requested-With") != "XMLHttpRequest":
                abort(403)
            if request.mimetype != "application/json":
                abort(415)

    @app.after_request
    def _no_cache(resp):
        if request.path.startswith("/static/") or request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store, max-age=0"
        return resp

    @app.route("/")
    def index():
        return send_from_directory(web_dir, "index.html")

    @app.route("/api/health")
    def health():
        return jsonify({
            "ok": True,
            "model": MODEL,
            "has_session": cloud.validate_session(),
        })

    @app.route("/api/config", methods=["GET", "POST"])
    def api_config():
        if request.method == "GET":
            cfg = config.load_config()
            tok = str(cfg.get("token") or "")
            return jsonify({
                "ip": cfg.get("ip", ""),
                "did": cfg.get("did", ""),
                "server": cfg.get("server", ""),
                "has_token": len(tok) == 32,
                "token_masked": (tok[:4] + "…" + tok[-4:]) if len(tok) == 32 else "",
                "has_session": cloud.validate_session(cfg.get("server")),
            })
        body = request.get_json(silent=True) or {}
        saved = config.load_config()
        ip = str(body.get("ip") or saved.get("ip") or "").strip()
        token = str(body.get("token") or saved.get("token") or "").strip()
        did = str(body.get("did") or saved.get("did") or "").strip()
        server = str(body.get("server") if "server" in body else saved.get("server") or "").strip()
        if not ip or not token:
            return jsonify({"ok": False, "error": "IP와 32자리 토큰이 필요합니다."}), 400
        try:
            info = SafeLocalMiio(ip, token, did).device_info()
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        config.save_config({"ip": ip, "token": token, "did": did, "server": server})
        svc.reset_caches()
        return jsonify({"ok": True, "info": info})

    @app.route("/api/status")
    def api_status():
        try:
            force = request.args.get("sync") == "1"
            return jsonify({"ok": True, **svc.get_status(force_local_config=force)})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/action", methods=["POST"])
    def api_action():
        body = request.get_json(silent=True) or {}
        name = str(body.get("name") or "").strip()
        try:
            res = svc.run_action(name, body)
            return jsonify({"ok": True, **res})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/clean/room", methods=["POST"])
    def api_clean_room():
        body = request.get_json(silent=True) or {}
        try:
            res = svc.run_action("room", body)
            return jsonify({"ok": True, **res})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/clean/zone", methods=["POST"])
    def api_clean_zone():
        body = request.get_json(silent=True) or {}
        try:
            res = svc.run_action("zone", body)
            return jsonify({"ok": True, **res})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/set", methods=["POST"])
    def api_set():
        body = request.get_json(silent=True) or {}
        key = str(body.get("key") or "").strip()
        try:
            res = svc.update_setting(key, body.get("value"))
            return jsonify({"ok": True, **res})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/map/data")
    def api_map_data():
        try:
            m = svc.get_map(refresh=request.args.get("refresh") == "1")
            return jsonify({
                "ok": True,
                "meta": m["meta"],
                "charge": m["charge_px"],
                "walls_px": m["walls_px"],
                "rooms": m["rooms"],
            })
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/map/image")
    def api_map_image():
        try:
            m = svc.get_map(refresh=request.args.get("refresh") == "1")
            return Response(m["png"], mimetype="image/png")
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/map/live")
    def api_map_live():
        try:
            return jsonify({"ok": True, **svc.get_live_map()})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/maps/list")
    def api_maps_list():
        try:
            return jsonify({"ok": True, **svc.list_maps()})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/maps/switch", methods=["POST"])
    def api_maps_switch():
        body = request.get_json(silent=True) or {}
        try:
            res = svc.switch_map(int(body["mapId"]))
            return jsonify({"ok": True, **res})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/walls/save", methods=["POST"])
    def api_walls_save():
        body = request.get_json(silent=True) or {}
        kind = str(body.get("kind") or "").strip()
        try:
            res = svc.save_walls(
                kind,
                adds=body.get("adds"),
                updates=body.get("updates"),
                deletes=body.get("deletes"),
            )
            return jsonify({"ok": True, **res})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/carpet/prefer/batch", methods=["POST"])
    def api_carpet_prefer_batch():
        body = request.get_json(silent=True) or {}
        try:
            res = svc.save_carpet_preferences(body.get("items") or [])
            return jsonify(res)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/consumables")
    def api_consumables():
        try:
            return jsonify({"ok": True, "items": svc.get_consumables()})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    @app.route("/api/consumables/reset", methods=["POST"])
    def api_consumables_reset():
        body = request.get_json(silent=True) or {}
        try:
            res = svc.reset_consumable(str(body.get("type") or ""))
            return jsonify({"ok": True, **res})
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 502

    return app


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def _pause_if_frozen() -> None:
    """Keep the console window open when double-clicked as an exe."""
    if config.FROZEN and sys.stdin and sys.stdin.isatty():
        try:
            input("Enter 키를 누르면 종료합니다...")
        except (EOFError, KeyboardInterrupt):
            pass


def _ensure_ready(force_setup: bool = False, force_relogin: bool = False) -> bool:
    """Run interactive setup/login when config or cloud session is missing."""
    cfg = config.load_config()
    missing = [k for k in ("ip", "token", "did") if not str(cfg.get(k) or "").strip()]
    if force_setup or missing or not config.load_session():
        print("[설정] Mi Home 계정으로 최초 설정을 시작합니다. (토큰·IP·DID 자동 탐색)")
        res = cloud.setup_interactive()
        if not res:
            print("[설정] 설정에 실패했습니다. Mi Home 계정과 네트워크를 확인하세요.")
            return False
        cfg.update(res)
        config.save_config(cfg)
        print("[설정] 완료. 웹 서버를 시작합니다.")
        return True
    if force_relogin or not cloud.validate_session(cfg.get("server")):
        print("[설정] Mi 클라우드 세션이 없거나 만료되어 다시 로그인합니다.")
        if not cloud.login_interactive(force=True):
            print("[설정] 로그인에 실패했습니다.")
            return False
        print("[설정] 로그인 완료. 웹 서버를 시작합니다.")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="JONR P20 Pro Web Controller")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "5050")))
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-prompt", action="store_true", help="대화형 설정/로그인을 건너뜀")
    parser.add_argument("--setup", action="store_true", help="설정(토큰·IP·DID)을 다시 진행")
    parser.add_argument("--relogin", action="store_true", help="Mi 클라우드 재로그인")
    parser.add_argument("--import-from", metavar="DIR", help="기존 폴더의 config.json/.xc_session.json 가져오기")
    args = parser.parse_args()

    if args.import_from:
        import setup_cli
        return setup_cli.import_from(args.import_from)

    host = "127.0.0.1"
    if _port_in_use(host, args.port):
        print(f"[오류] 포트 {args.port}이 이미 사용 중입니다. 이미 실행 중인지 확인하세요.")
        _pause_if_frozen()
        return 1

    if not args.no_prompt:
        if not _ensure_ready(args.setup, args.relogin):
            _pause_if_frozen()
            return 1

    url = f"http://{host}:{args.port}"
    if not args.no_browser:
        t = threading.Timer(1.0, lambda: webbrowser.open(url))
        t.daemon = True
        t.start()

    print(f"JONR P20 Pro Web Controller -> {url}  (종료: Ctrl+C 또는 창 닫기)")
    app = create_app(port=args.port)
    app.run(host=host, port=args.port, debug=False, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
