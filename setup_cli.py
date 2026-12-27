"""CLI setup and session management for JONR P20 Pro Web Controller."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from jonr_app import cloud, config


def import_from(source_dir: str) -> int:
    src = Path(source_dir)
    if not src.is_dir():
        print(f"[오류] 폴더를 찾을 수 없습니다: {src}")
        return 1

    imported_any = False
    src_cfg = src / "config.json"
    if src_cfg.is_file():
        data = json.loads(src_cfg.read_text(encoding="utf-8"))
        cleaned = {
            "ip": str(data.get("ip") or "").strip(),
            "token": str(data.get("token") or "").strip(),
            "did": str(data.get("did") or "").strip(),
            "server": str(data.get("server") or "").strip(),
        }
        config.save_config(cleaned)
        print("[완료] config.json을 가져왔습니다.")
        imported_any = True

    src_sess = src / ".xc_session.json"
    if src_sess.is_file():
        sess = json.loads(src_sess.read_text(encoding="utf-8"))
        config.save_session(sess)
        print("[완료] .xc_session.json을 가져왔습니다.")
        imported_any = True

    if not imported_any:
        print("[안내] 가져올 config.json 또는 .xc_session.json이 없습니다.")
        return 1

    cfg = config.load_config()
    if cfg.get("did") and not cfg.get("server") and cloud.validate_session():
        try:
            _, _, srv = cloud.get_properties_cached(cfg["did"], [(2, 2)])
            print(f"[완료] 기기 서버 자동 감지: {srv}")
        except Exception as exc:
            print(f"[경고] 서버 자동 감지 실패 (첫 실행 시 재시도됨): {exc}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="JONR P20 Pro 설정 도구")
    parser.add_argument("--relogin", action="store_true", help="Mi 클라우드 세션만 갱신")
    parser.add_argument("--import-from", metavar="DIR", help="기존 폴더에서 config.json/.xc_session.json 가져오기")
    args = parser.parse_args()

    if args.import_from:
        return import_from(args.import_from)

    if args.relogin:
        print("[설정] Mi 클라우드 재로그인을 시작합니다.")
        ok = cloud.login_interactive(force=True)
        print("[완료] 세션 갱신 성공." if ok else "[실패] 로그인에 실패했습니다.")
        return 0 if ok else 1

    print("[설정] Mi Home 계정으로 최초 설정을 시작합니다.")
    res = cloud.setup_interactive()
    if not res:
        return 1
    cfg = config.load_config()
    cfg.update(res)
    config.save_config(cfg)
    print("[완료] 설정 저장됨. `python server.py` 또는 `run.bat`으로 실행하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
