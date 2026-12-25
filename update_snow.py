#!/usr/bin/env python3
"""越後湯澤積雪情報自動抓取。

來源：
- tenki.jp 各雪場頁（日本気象協会）：狀態、積雪、過去24小時降雪、
  今日高低溫、明日與未來2週降雪預測、纜車/雪道總數；
  岩原頁「2週間天気…発表」發表時間存入 forecastPublishedAtJst。
- 湯澤町役場積雪頁：積雪、今日降雪、本季最高、氣溫、天氣、觀測時間。

抓取或解析失敗的欄位保留 data.json 舊值，不清成 null；
全部來源失敗時不寫檔並以非零狀態結束（workflow 不會 commit）。
中里スノーウッド在 tenki.jp 無對應雪場頁（2026-12-20 查證），
保留舊值不抓取。

停止日期：2027 年 3 月底雪季結束，自動更新只到 2027-03-31（日本時間）
全天為止。2027-04-01 00:00 JST 之後直接結束，不抓數據、不寫
data.json；workflow 排程仍會觸發但無變更可 commit，實質停止更新。
"""

import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

JST = timezone(timedelta(hours=9))
# 2027 年 3 月底雪季結束：2027-03-31 全天照常更新，
# 2027-04-01 00:00 JST 之後停止抓取（見模組 docstring）。
STOP_AT_JST = datetime(2027, 4, 1, 0, 0, tzinfo=JST)
DATA_PATH = Path(__file__).resolve().parent / "data.json"
USER_AGENT = "yuzawa-snow-updater/1.0 (+https://github.com/paiih/yuzawa-snow)"
REQUEST_INTERVAL_SEC = 1.5
TIMEOUT_SEC = 20
MAX_RETRIES = 2

# tenki.jp 雪場 ID（https://tenki.jp/season/ski/4/18/<id>/）
TENKI_IDS = {
    "iwappara": 13113,
    "kandatsu": 13151,
    "maiko": 13124,
    "ishiuchi": 13122,
    "gala": 13155,
    "kagura": 13117,
    "naeba": 13114,
    "yuzawa-kogen": 13119,
    "naspa": 13161,
    "ipponsugi": 10222,
    "yuzawa-nakazato": 13112,
    # nakazato-snow-wood: tenki.jp 無此雪場頁，保留舊值
    "yuzawa-park": 13121,
    "joetsu-kokusai": 13125,
}

# 各雪場官方即時影像連結（無官方連結者省略，套用時為 None）。
# 每次執行皆由程式套用至 data.json，避免 data.json 重建時遺失。
LIVE_CAM_URLS = {
    "iwappara": "https://www.youtube.com/@iwapparachannel/live",
    "kandatsu": "https://www.kandatsu.com/live/",
    "ishiuchi": "https://ishiuchi.or.jp/winter/livecamera/",
    "gala": "https://gala.co.jp/livecam/",
    "kagura": "https://www.princehotels.co.jp/ski/kagura/livecamera/",
    "naeba": "https://www.princehotels.co.jp/ski/naeba/livecamera/",
    "yuzawa-kogen": "https://www.yuzawakogen.com/live_camera/",
    "nakazato-snow-wood": "https://www.angel-g.co.jp/webcamera/",
}

TOWN_HALL_URL = (
    "https://www.town.yuzawa.lg.jp/kurashinojoho/"
    "kurashi_tetsuzuki/3/3/3359.html"
)

STATUS_MAP = [
    ("一部滑走可", "open"),
    ("全面滑走可", "open"),
    ("滑走可", "open"),
    ("オープン前", "delayed"),
    ("滑走不可", "delayed"),
    ("一時閉鎖", "suspended"),
    ("クローズ", "suspended"),
    ("営業終了", "suspended"),
    ("休業", "suspended"),
]


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            text = data.strip()
            if text:
                self.parts.append(text)


def html_to_text(html):
    parser = TextExtractor()
    parser.feed(html)
    text = " ".join(parser.parts)
    # 正規化負號：町役場頁用 U+2212（−1.9℃）、部分頁面用全形 －，
    # 統一轉 ASCII '-'，否則 regex 的 -? 認不到負溫度、會保留舊值。
    return text.replace("−", "-").replace("－", "-")


def fetch_text(url):
    last_error = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT}
            )
            with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as resp:
                raw = resp.read()
            return html_to_text(raw.decode("utf-8", errors="replace"))
        except Exception as exc:  # noqa: BLE001 - 記錄後重試
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed: {url}: {last_error}")


def weather_zh(ja):
    return (
        ja.replace("曇", "陰")
        .replace("のち", "後")
        .replace("時々", "時")
        .replace("か雪", "或雪")
        .replace("か雨", "或雨")
        .replace("晴れ", "晴")
    )


def forecast_published_at(day, hour, minute, today):
    """由「N日HH:MM発表」推算發表日期，回傳 "YYYY-MM-DD HH:MM"。

    發表日大於今天日期時視為上月（跨年時為去年12月）；
    日期不存在（如2月30日）時往前一個月再試，仍不成立回傳 None。
    """
    if not (1 <= day <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    year, month = today.year, today.month
    if day > today.day:
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    for _ in range(2):
        try:
            datetime(year, month, day)
        except ValueError:
            month -= 1
            if month == 0:
                year, month = year - 1, 12
            continue
        return f"{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}"
    return None


def parse_tenki(text, today):
    """回傳 dict；解析不到的欄位不放進 dict（保留舊值）。"""
    result = {}

    # 今日：高低溫
    m = re.search(r"今日\s*\d+月\d+日.*?最高\s*(-?\d+)\s*℃\s*最低\s*(-?\d+)\s*℃", text)
    if m:
        result["tempHighC"] = int(m.group(1))
        result["tempLowC"] = int(m.group(2))

    # 狀況、雪質、積雪、過去24時間降雪
    m = re.search(
        r"ゲレンデの積雪\s*状況\s*(\S+)\s*雪質\s*(\S*)\s*積雪\s*(---|-?\d+cm)"
        r"\s*降雪状況\s*過去24時間\s*(-?\d+)cm",
        text,
    )
    if m:
        status_ja, snow_quality, depth, snowfall24 = m.groups()
        for ja, code in STATUS_MAP:
            if ja in status_ja:
                result["status"] = code
                break
        note = f"tenki.jp 狀況：{status_ja}"
        if snow_quality and snow_quality != "---":
            note += f"，雪質：{snow_quality}"
        result["note"] = note
        # tenki.jp 僅提供單一積雪值（對應山頂／最大積雪），寫入 snowTopCm；
        # 山麓積雪未由 tenki.jp 提供，固定為 None 避免與山頂值混淆。
        result["snowBaseCm"] = None
        if depth != "---":
            result["snowTopCm"] = int(depth[:-2])
        result["snowfall24hCm"] = int(snowfall24)

    # 纜車/雪道總數（基本情報）
    m = re.search(r"リフト・ゴンドラ\s*(\d+)\s*基", text)
    if m:
        result["liftsTotal"] = int(m.group(1))
    m = re.search(r"ゲレンデ本数\s*(\d+)\s*本", text)
    if m:
        result["coursesTotal"] = int(m.group(1))

    # 明日預測
    forecast = []
    m = re.search(
        r"明日\s*\d+月\d+日\s*\([日月火水木金土]\)\s*(\S+)\s*最高\s*(-?\d+)\s*℃"
        r"\s*最低\s*(-?\d+)\s*℃.*?降雪：\s*(-?\d+)cm",
        text,
    )
    if m:
        forecast.append(
            {
                "date": (today + timedelta(days=1)).isoformat(),
                "weather": weather_zh(m.group(1)),
                "tempHighC": int(m.group(2)),
                "tempLowC": int(m.group(3)),
                "snowfallCm": int(m.group(4)),
            }
        )

    # 未來2週預測（後天起）；標題含發表時間，如「2週間天気20日16:00発表」
    header = re.search(r"2週間天気\s*(\d{1,2})日\s*(\d{1,2}):(\d{2})発表", text)
    if header:
        published = forecast_published_at(
            int(header.group(1)), int(header.group(2)),
            int(header.group(3)), today,
        )
        if published:
            result["forecastPublishedAtJst"] = published
    two_week = text[header.end():] if header else ""
    for m in re.finditer(
        r"(\d{1,2})月(\d{1,2})日\s*\(\s*[日月火水木金土]\s*\)\s*(?:[A-E]\s+)?(\S+)\s+"
        r"(-?\d+)\s+(-?\d+)\s+\d+\s+(-?\d+)",
        two_week,
    ):
        month, day = int(m.group(1)), int(m.group(2))
        year = today.year + (1 if month < today.month else 0)
        try:
            date = datetime(year, month, day).date()
        except ValueError:
            continue
        if date <= today + timedelta(days=1):
            continue
        forecast.append(
            {
                "date": date.isoformat(),
                "weather": weather_zh(m.group(3)),
                "tempHighC": int(m.group(4)),
                "tempLowC": int(m.group(5)),
                "snowfallCm": int(m.group(6)),
            }
        )

    forecast.sort(key=lambda f: f["date"])
    if len(forecast) >= 7:
        result["forecast"] = forecast[:7]
        result["forecast3dCm"] = sum(f["snowfallCm"] for f in forecast[:3])
        result["forecast7dCm"] = sum(f["snowfallCm"] for f in forecast[:7])
    return result


def parse_town_hall(text):
    result = {}
    m = re.search(r"令和(\d+)年(\d+)月(\d+)日（午前(\d+)時現在）", text)
    if m:
        reiwa, month, day, hour = (int(g) for g in m.groups())
        result["observedAtJst"] = (
            f"{2018 + reiwa:04d}-{month:02d}-{day:02d} {hour:02d}:00"
        )
    m = re.search(r"積雪\s*(-?\d+)cm", text)
    if m:
        result["snowDepthCm"] = int(m.group(1))
    m = re.search(r"一日の降雪量\s*(-?\d+)cm", text)
    if m:
        result["snowfallDayCm"] = int(m.group(1))
    m = re.search(r"天気\s*(\S+?)\s*気温", text)
    if m:
        result["weather"] = weather_zh(m.group(1))
    m = re.search(r"気温\s*(-?[\d.]+)℃", text)
    if m:
        result["tempC"] = float(m.group(1))
    m = re.search(r"最高積雪値.*?(-?\d+)\s*センチメートル", text)
    if m:
        result["seasonMaxCm"] = int(m.group(1))
    return result


def should_stop(now_jst):
    """2027-04-01 00:00 JST 之後回傳 True（雪季結束，停止更新）。"""
    return now_jst >= STOP_AT_JST


def main():
    now_jst = datetime.now(JST)
    if should_stop(now_jst):
        print(
            f"stopped: {now_jst.strftime('%Y-%m-%d %H:%M')} JST 已過 "
            "2027-03-31，雪季結束，不抓數據、不寫 data.json"
        )
        return 0
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    today = now_jst.date()
    successes = []
    failures = []

    for resort in data["resorts"]:
        resort["liveCamUrl"] = LIVE_CAM_URLS.get(resort["id"])
        tenki_id = TENKI_IDS.get(resort["id"])
        if tenki_id is None:
            failures.append(f"{resort['id']}: tenki.jp 無頁面，保留舊值")
            continue
        url = f"https://tenki.jp/season/ski/4/18/{tenki_id}/"
        try:
            parsed = parse_tenki(fetch_text(url), today)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{resort['id']}: {exc}")
            time.sleep(REQUEST_INTERVAL_SEC)
            continue
        if not parsed:
            failures.append(f"{resort['id']}: 解析無結果，保留舊值")
            time.sleep(REQUEST_INTERVAL_SEC)
            continue
        forecast = parsed.pop("forecast", None)
        published = parsed.pop("forecastPublishedAtJst", None)
        resort.update(parsed)
        resort["sourceUrl"] = url
        if resort["id"] == "iwappara" and forecast:
            data["forecast"] = forecast
            data["forecastSourceUrl"] = url
        if resort["id"] == "iwappara" and published:
            data["forecastPublishedAtJst"] = published
        successes.append(resort["id"])
        time.sleep(REQUEST_INTERVAL_SEC)

    try:
        town = parse_town_hall(fetch_text(TOWN_HALL_URL))
        if town:
            data.setdefault("townHall", {}).update(town)
            successes.append("townHall")
        else:
            failures.append("townHall: 解析無結果，保留舊值")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"townHall: {exc}")

    for line in failures:
        print(f"WARN {line}", file=sys.stderr)
    print(f"updated: {', '.join(successes) if successes else '(none)'}")

    if not successes:
        print("ERROR all sources failed; data.json unchanged", file=sys.stderr)
        return 1

    data["asOfJst"] = now_jst.strftime("%Y-%m-%d %H:%M")
    DATA_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"asOfJst={data['asOfJst']} JST")
    return 0


if __name__ == "__main__":
    sys.exit(main())
