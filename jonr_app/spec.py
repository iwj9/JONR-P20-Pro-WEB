"""MIoT v4 specification constants and Korean UI mappings for JONR P20 Pro."""
from __future__ import annotations

MODEL = "xtl.vacuum.xm2216"

# HARD INVARIANT: Reading (17, 32) consumables or (17, 36) message directly
# from the device (local miIO or cloud datasource=1/2) causes the firmware to
# immediately emit MIoT event 17.3 (message-notification) to Xiaomi Cloud,
# spamming all Xiaomi Home mobile/tablet apps.
FORBIDDEN_DIRECT_PROPS: frozenset[tuple[int, int]] = frozenset({(17, 32), (17, 36)})

# All 35 properties queried safely via Xiaomi Cloud cache (datasource=3).
CLOUD_CACHE_PROPS: tuple[tuple[int, int], ...] = (
    (2, 2), (16, 1), (17, 9), (17, 34), (17, 35), (17, 36),
    (17, 48), (17, 49), (17, 26), (17, 27),
    (17, 10), (17, 11), (17, 12), (17, 13), (17, 14), (17, 15),
    (17, 6), (17, 20), (17, 21), (17, 22),
    (17, 23), (17, 7), (17, 43), (17, 44), (17, 1), (17, 19),
    (17, 65), (17, 2), (17, 25), (17, 32), (17, 45),
    (17, 74), (17, 75), (17, 79), (1, 4),
)

# Static configuration properties that may be missing (-704220043) in cloud cache
# and can be read safely once via local miIO without triggering notifications.
SAFE_LOCAL_CONFIG_PROPS: tuple[tuple[int, int], ...] = (
    (17, 10), (17, 11), (17, 12), (17, 13), (17, 14), (17, 15),
    (17, 6), (17, 20), (17, 21), (17, 22),
    (17, 23), (17, 7), (17, 43), (17, 44), (17, 1), (17, 19),
    (17, 65), (17, 2), (17, 25), (17, 45),
    (17, 74), (17, 75),
)

assert FORBIDDEN_DIRECT_PROPS.isdisjoint(SAFE_LOCAL_CONFIG_PROPS), (
    "SAFE_LOCAL_CONFIG_PROPS must never include FORBIDDEN_DIRECT_PROPS"
)

# Status codes (siid 2, piid 2) where the robot is physically moving / mapping
# and live map polling is useful. Strictly excludes Idle(1), Charging(9),
# Charged(13), Sleeping(16), StationWorking(18).
ACTIVE_MOVING_STATUSES: frozenset[int] = frozenset({2, 4, 5, 7, 10, 12, 14, 17, 20, 21, 23})

# Status codes that represent an active cleaning/return task
TASK_STATUS_CODES: frozenset[int] = frozenset({2, 4, 5, 6, 7, 10, 12, 17, 19, 20, 21})

ACTIVE_STATION_TOKENS: frozenset[str] = frozenset({
    "WashMop", "BackWashMop", "BPReturn", "BPPauseReturn", "BackWashPause",
})

POST_CLEAN_STATION_TOKENS: frozenset[str] = frozenset({
    "HotDry", "WindDry", "ClctDust", "BackClctDust", "BackClctPause",
})

STATION_TOKENS: frozenset[str] = ACTIVE_STATION_TOKENS | POST_CLEAN_STATION_TOKENS

STATUS_KO: dict[int, str] = {
    1: "대기",
    2: "바쁨",
    3: "지연",
    4: "물걸레 중",
    5: "흡입+물걸레 중",
    6: "일시정지",
    7: "흡입 청소 중",
    8: "오류",
    9: "충전 중",
    10: "복귀 중",
    11: "충전 중단",
    12: "걸레 세척 복귀",
    13: "충전 완료",
    14: "지도 생성 중",
    15: "업데이트 중",
    16: "절전",
    17: "위치 확인 중",
    18: "스테이션 동작 중",
    19: "매핑 일시정지",
    20: "충전 복귀 중단",
    21: "세척 복귀 중단",
    22: "기기 연결 중",
    23: "먼지 비움 복귀",
}

ROBOT_STATUS_KO: dict[str, str] = {
    "Asleep": "휴면 중",
    "Relocate": "위치 확인 중",
    "WashMop": "걸레 세척 중",
    "ClctDust": "먼지통 비우는 중",
    "HotDry": "걸레 열풍건조 중",
    "WindDry": "걸레 송풍건조 중",
    "BackWashMop": "걸레 세척하러 복귀",
    "BackClctDust": "먼지통 비우러 복귀",
    "BackWashPause": "복귀 중지",
    "BackClctPause": "복귀 중지",
    "BPPauseReturn": "복귀 중지",
    "BPReturn": "스테이션으로 복귀",
    "Charging": "충전 중",
    "ChargeAsleep": "충전 완료",
}

CLEAN_MODES: dict[int, str] = {
    0: "흡입+물걸레",
    1: "흡입만",
    2: "물걸레만",
    3: "흡입 후 물걸레",
    4: "커스텀",
}

FAN_MODES: dict[int, str] = {0: "저소음", 1: "표준", 2: "강력", 3: "터보"}
WATER_MODES: dict[int, str] = {0: "낮음", 1: "보통", 2: "높음"}
ROUTE_MODES: dict[int, str] = {0: "쾌속", 1: "일반", 2: "꼼꼼"}
CARPET_STRATEGIES: dict[int, str] = {0: "적응", 1: "회피", 2: "통과", 3: "무시"}

CONSUMABLE_KO: dict[str, str] = {
    "sideBrush": "사이드 브러시",
    "rollBrush": "메인 브러시",
    "filter": "먼지통 필터",
    "mop": "걸레 패드",
    "dustbag": "더스트백",
    "engineSensor": "본체 센서",
    "mopCleaningTrough": "걸레 세척 싱크",
    "filterScreen": "오수통 필터 스크린",
}

MESSAGE_CODES_KO: dict[int, str] = {
    1001: "먼지통이 분리되었습니다.",
    1002: "물통이 분리되었습니다.",
    1003: "충돌 센서를 확인해 주세요.",
    1004: "바퀴가 공중에 떴습니다.",
    1005: "낙하 센서를 닦아 주세요.",
    1006: "스테이션 전원을 확인해 주세요.",
    1007: "배터리가 부족합니다.",
    1008: "걸레 패드를 확인해 주세요.",
    1009: "먼지통을 비워 주세요.",
    1010: "정수통에 물을 채워 주세요.",
    1011: "오수통을 비워 주세요.",
    1012: "더스트백이 가득 찼습니다.",
    1013: "세척 싱크를 확인해 주세요.",
    1014: "청소가 완료되었습니다.",
    1015: "충전을 시작합니다.",
    2001: "사이드 브러시를 정기적으로 교체해 주세요.",
    2002: "메인 브러시를 정기적으로 교체해 주세요.",
    2003: "먼지통 필터를 정기적으로 교체해 주세요.",
    2004: "걸레 패드를 정기적으로 교체해 주세요.",
    2005: "더스트백을 정기적으로 교체해 주세요.",
    2006: "걸레 세척 싱크를 정기적으로 청소해 주세요.",
    2007: "오수통 필터를 정기적으로 청소해 주세요.",
    2008: "본체 센서를 정기적으로 닦아 주세요.",
}

ERROR_CODES_KO: dict[int, str] = {
    4001: "LDS 레이저 센서가 막혔거나 회전하지 않습니다.",
    4003: "전면 범퍼가 눌려 있습니다.",
    4004: "낙하 센서가 감지되었습니다. 센서를 닦아 주세요.",
    4005: "구동 바퀴 이상이 감지되었습니다.",
    4006: "메인 브러시가 엉켰습니다. 이물질을 제거해 주세요.",
    4007: "사이드 브러시가 엉켰습니다.",
    4008: "바퀴가 지면에서 떴습니다. 평평한 바닥에 놓아 주세요.",
    4009: "먼지통이 장착되지 않았습니다.",
    4010: "로봇이 갇혀 이동할 수 없습니다.",
    4011: "금지 구역 내부에 있습니다. 밖으로 이동해 주세요.",
    4012: "배터리가 매우 부족하여 종료됩니다.",
    4013: "충전 도크를 찾을 수 없습니다.",
    4014: "걸레 모터 이상이 감지되었습니다.",
    4015: "흡입 팬 이상이 감지되었습니다.",
    4901: "스테이션 정수통 물이 부족합니다.",
    4902: "스테이션 오수통이 가득 찼거나 장착되지 않았습니다.",
    4903: "스테이션 더스트백이 가득 찼거나 장착되지 않았습니다.",
}

# Action definitions: name -> (siid, aiid, default_in_params)
ACTION_SPEC: dict[str, tuple[int, int, list]] = {
    "start": (17, 1, [1, "[]"]),
    "stop": (17, 3, []),
    "pause": (17, 2, [7]),
    "resume": (17, 2, [8]),
    "dock": (16, 1, []),
    "locate": (17, 4, []),
    "spot": (17, 1, [6, ""]),
    "wash": (17, 40, [True]),
    "dry": (17, 41, [True]),
    "collect": (17, 42, [True]),
}

# Setting definitions: key -> (siid, aiid, value_type, prop_coord)
SETTING_SPEC: dict[str, tuple[int, int, type, tuple[int, int]]] = {
    "fan": (17, 26, int, (17, 13)),
    "water": (17, 27, int, (17, 12)),
    "mode": (17, 46, int, (17, 10)),
    "count": (17, 28, int, (17, 14)),
    "route": (17, 50, int, (17, 65)),
    "volume": (17, 31, int, (17, 15)),
    "child_lock": (17, 36, bool, (17, 6)),
    "disturb": (17, 24, bool, (17, 1)),
    "carpet_prefer": (17, 33, int, (17, 11)),
    "carpet_boost": (17, 34, bool, (17, 7)),
    "carpet_twice": (17, 55, bool, (17, 74)),
    "carpet_first": (17, 56, bool, (17, 75)),
    "drying": (17, 48, bool, (17, 21)),
    "drying_time": (17, 43, int, (17, 22)),
    "mop_freq": (17, 44, int, (17, 23)),
    "dust_collection": (17, 32, int, (17, 20)),
    "break_clean": (17, 25, bool, (17, 2)),
    "mop_augment": (17, 35, bool, (17, 43)),
}
