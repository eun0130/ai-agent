# -*- coding: utf-8 -*-
"""날씨 조회 도구 — Open-Meteo API(키 불필요)로 특정 일자·위치의 하루 날씨를 가져온다.

- 최근·미래 날짜(오늘 기준 과거 90일 ~ 미래 15일)는 예보 API를 쓴다.
- 그보다 오래된 날짜는 과거 기록(ERA5 재분석) API를 쓴다. 기록은 며칠 늦게 채워진다.
- 시간대는 `timezone=auto`로 해당 위치의 현지 날짜 기준이다.

표준 라이브러리(urllib)만 쓴다.
"""

import datetime
import json
import urllib.error
import urllib.parse
import urllib.request

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
TIMEOUT = 15                 # 초
FORECAST_PAST_DAYS = 90      # 예보 API가 받아 주는 과거 범위(약 92일) 안쪽으로 잡는다
FORECAST_FUTURE_DAYS = 15    # 예보 API의 최대 예보 기간(16일, 오늘 포함)

_DAILY_COMMON = ["weather_code", "temperature_2m_max", "temperature_2m_min",
                 "precipitation_sum", "wind_speed_10m_max"]
_DAILY_FORECAST_ONLY = ["precipitation_probability_max"]

# WMO 날씨 코드 → 한국어
_WMO = {
    0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림",
    45: "안개", 48: "서리 안개",
    51: "약한 이슬비", 53: "이슬비", 55: "강한 이슬비",
    56: "약한 어는 이슬비", 57: "강한 어는 이슬비",
    61: "약한 비", 63: "비", 65: "강한 비",
    66: "약한 어는 비", 67: "강한 어는 비",
    71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈",
    80: "약한 소나기", 81: "소나기", 82: "강한 소나기",
    85: "약한 눈 소나기", 86: "강한 눈 소나기",
    95: "뇌우", 96: "약한 우박을 동반한 뇌우", 99: "강한 우박을 동반한 뇌우",
}


def _fetch(url, params):
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(url + "?" + query, headers={"User-Agent": "agent-lab"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # Open-Meteo는 오류 사유를 {"error": true, "reason": "..."}로 돌려준다.
        try:
            reason = json.loads(e.read().decode("utf-8")).get("reason", "")
        except Exception:                               # noqa: BLE001
            reason = ""
        raise RuntimeError("날씨 API 오류 (HTTP %d) %s" % (e.code, reason))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError("날씨 API에 연결하지 못했습니다: %s" % getattr(e, "reason", e))


DATE_MARK = "[오늘 날짜]"
_WEEKDAYS = "월화수목금토일"


def date_context_item():
    """오늘 날짜를 모델 입력 메시지로 만든다. 모델은 오늘이 며칠인지 모르므로
    '오늘'·'내일'·'지난주' 같은 말을 날짜로 바꾸려면 이것이 있어야 한다 (도구 탭 대화용)."""
    today = datetime.date.today()
    return {"role": "developer",
            "content": "%s %s (%s요일). '오늘'·'내일'·'어제' 같은 상대 날짜는 이 날짜를 기준으로 "
                       "YYYY-MM-DD로 바꾼다." % (DATE_MARK, today.isoformat(), _WEEKDAYS[today.weekday()])}


def _has_data(data):
    daily = (data or {}).get("daily") or {}
    return any((daily.get(k) or [None])[0] is not None
               for k in ("weather_code", "temperature_2m_max"))


def get_weather(date="", latitude=None, longitude=None):
    """date(YYYY-MM-DD), 위도, 경도를 받아 그날의 날씨 요약을 돌려준다."""
    # ── 입력 확인 ──
    try:
        day = datetime.date.fromisoformat(str(date).strip())
    except ValueError:
        return {"오류": "date는 YYYY-MM-DD 형식이어야 합니다.", "받은 값": date}
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return {"오류": "latitude·longitude는 숫자여야 합니다.",
                "받은 값": {"latitude": latitude, "longitude": longitude}}
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return {"오류": "위도는 -90~90, 경도는 -180~180 범위여야 합니다."}

    today = datetime.date.today()
    if day > today + datetime.timedelta(days=FORECAST_FUTURE_DAYS):
        return {"오류": "예보는 오늘부터 %d일 뒤(%s)까지만 조회할 수 있습니다."
                        % (FORECAST_FUTURE_DAYS, today + datetime.timedelta(days=FORECAST_FUTURE_DAYS))}
    if day < datetime.date(1940, 1, 1):
        return {"오류": "과거 기록은 1940-01-01 이후만 있습니다."}

    use_forecast = day >= today - datetime.timedelta(days=FORECAST_PAST_DAYS)
    daily = _DAILY_COMMON + (_DAILY_FORECAST_ONLY if use_forecast else [])
    params = {"latitude": lat, "longitude": lon, "daily": ",".join(daily),
              "timezone": "auto", "start_date": day.isoformat(), "end_date": day.isoformat()}

    # ── 조회 ──
    try:
        data = _fetch(FORECAST_URL if use_forecast else ARCHIVE_URL, params)
        if use_forecast and day < today and not _has_data(data):
            # 예보 API는 과거 범위를 받아 주지만 약 두 달보다 오래된 날은 값이 null로 온다(실측).
            # 그런 날은 과거 기록 API에 값이 있으므로 그쪽으로 다시 조회한다.
            use_forecast = False
            params["daily"] = ",".join(_DAILY_COMMON)
            data = _fetch(ARCHIVE_URL, params)
    except RuntimeError as e:
        return {"오류": str(e)}

    values = data.get("daily") or {}
    units = data.get("daily_units") or {}

    def pick(key):
        arr = values.get(key) or []
        return arr[0] if arr else None

    def with_unit(key):
        v = pick(key)
        return None if v is None else "%s%s" % (v, units.get(key, ""))

    code = pick("weather_code")
    if code is None and pick("temperature_2m_max") is None:
        return {"오류": "해당 날짜의 데이터가 아직 없습니다. 과거 기록은 며칠 늦게 채워집니다.",
                "날짜": day.isoformat()}

    result = {
        "날짜": day.isoformat(),
        "위치": {"위도": data.get("latitude", lat), "경도": data.get("longitude", lon),
               "시간대": data.get("timezone", "")},
        "구분": "예보" if day >= today else "과거 기록",
        "날씨": _WMO.get(code, "알 수 없음 (코드 %s)" % code) if code is not None else None,
        "최고 기온": with_unit("temperature_2m_max"),
        "최저 기온": with_unit("temperature_2m_min"),
        "강수량": with_unit("precipitation_sum"),
        "최대 풍속": with_unit("wind_speed_10m_max"),
    }
    if use_forecast and day >= today:
        result["강수 확률"] = with_unit("precipitation_probability_max")
    return {k: v for k, v in result.items() if v is not None}


# ── 도구 목록 (registry가 내장 도구로 합친다) ─────────────────────────

TOOLS = [
    {
        "name": "get_weather",
        "description": "특정 일자와 위치(위도·경도)의 하루 날씨(날씨 상태, 최고·최저 기온, 강수량, "
                       "최대 풍속, 미래 날짜면 강수 확률)를 조회한다. 과거 날짜(1940년 이후)와 "
                       "오늘부터 15일 뒤까지의 예보를 조회할 수 있다. 지명만 주어지면 그 지역의 "
                       "대표 위도·경도를 직접 넣는다(예: 서울 37.5665, 126.9780). "
                       "'오늘'·'내일' 같은 말은 YYYY-MM-DD 날짜로 바꿔 넣는다.",
        "parameters": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "조회할 날짜, YYYY-MM-DD 형식 (현지 날짜 기준)"},
                "latitude": {"type": "number", "description": "위도 (-90 ~ 90)"},
                "longitude": {"type": "number", "description": "경도 (-180 ~ 180)"},
            },
            "required": ["date", "latitude", "longitude"],
        },
        "function": get_weather,
    },
]
