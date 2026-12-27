# JONR P20 Pro 웹 컨트롤러

JONR P20 Pro (`xtl.vacuum.xm2216`) 로봇청소기를 PC 브라우저에서 제어하는 로컬 웹 애플리케이션입니다. (비공식 프로젝트)

## v1.1.0 주요 변경점

- **문턱 4점 사각형 지원**: 로봇이 실제로 사용하는 4개 꼭짓점(8개 좌표) 형식으로 저장합니다. 추가 방식 `직선`(미닫이 10cm / 문지방 20cm 띠) 또는 `사각형`(자유 크기)을 선택할 수 있고, 구버전이 저장한 손상된 2점 문턱을 일괄 복구할 수 있습니다.
- **Xiaomi Home 알림 스팸 제거**: 상태 조회는 Mi 클라우드 캐시(`datasource=3`)만 사용하고, 알림을 유발하는 `17.32`/`17.36`을 기기에 직접 조회하지 않습니다.
- **HiDPI 지도**: 확대해도 선명한 라벨과, 확대 배율에 비례해 커지는 로봇/스테이션 아이콘.
- 구역 청소 최대 10개, 카펫별 개별 청소 전략, 소모품 확인.

## Windows 사용법 (Python 불필요)

1. [Releases](https://github.com/iwj9/JONR-P20-Pro-WEB/releases)에서 `JONR-P20-Pro-portable.zip`을 받아 압축을 풉니다.
2. `JONR-P20-Pro.exe`를 실행합니다.
   - 최초 실행(또는 세션 만료) 시 같은 창에서 Mi Home 계정 로그인과 기기 자동 탐색이 진행되고, 완료되면 바로 웹 서버가 시작되어 브라우저가 열립니다.
   - 이미 설정되어 있으면 바로 웹 서버가 실행됩니다. (`http://127.0.0.1:5050`)
3. 기기 변경이나 재로그인이 필요하면 `재설정(로그인).bat`을 실행합니다.

설정(`config.json`)과 세션(`.xc_session.json`)은 exe와 같은 폴더에 저장됩니다. 토큰이 들어 있으므로 절대 공유하지 마세요. 서명되지 않은 exe라 SmartScreen 경고가 뜰 수 있습니다("추가 정보 → 실행").

## 소스에서 실행

```bat
pip install -r requirements.txt
python server.py            # 설정이 없으면 자동으로 로그인 절차 시작
python server.py --setup    # 설정 다시 진행
python server.py --relogin  # 클라우드 재로그인
```

기존 앱의 설정 가져오기: `python server.py --import-from "<기존 폴더>"`

## 빌드

```bat
pip install pyinstaller
python build.py
python package.py
```

태그(`v*`)를 푸시하면 GitHub Actions가 빌드·스모크 테스트 후 Release에 ZIP을 올립니다.

## 경고

- 비공식 프로젝트이며 JONR/Xiaomi와 무관합니다. 지도·문턱·카펫 저장은 실제 기기 설정을 변경합니다.
- 서버는 `127.0.0.1`에만 바인딩됩니다. 외부에 노출하지 마세요.
- 소프트웨어는 있는 그대로(AS IS) 제공됩니다. MIT License.
