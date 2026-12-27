#!/usr/bin/env python3
"""越後湯澤積雪情報自動抓取。

來源：
- tenki.jp 各雪場頁（日本気象協会）：狀態、山頂／最大積雪、過去24小時降雪、
  今日高低溫、明日與未來2週降雪預測、纜車/雪道總數；
  岩原頁「2週間天気…発表」發表時間存入 forecastPublishedAtJst。
- 越後湯沢観光ナビ（e-yuzawa.gr.jp/ski-print/）：補充湯澤町內 11 場清晨官方回報積雪、
  開幕前積雪以及中里スノーウッド（tenki.jp 無頁面）之營業狀態。
- 各雪場官方網站（OFFICIAL_SCRAPE_IDS，共 7 場靜態 HTML）：補充積雪量
  （神立另補開放纜車／雪道數、舞子若公布山麓值一併補上）；失敗時略過不影響更新。
  全部 14 場官方網址定義於 OFFICIAL_URLS，每次執行寫入 officialUrl。
- SnowJapan Yuzawa Now：補充每日查證官網後發布之各雪場山麓／山頂雙積雪
  （僅在當日報表或山頂值一致時寫入 snowBaseCm，避免新舊錯配）。
- 湯澤町役場積雪頁：積雪、今日降雪、本季最高、氣溫、天氣、觀測時間。

抓取或解析失敗的欄位保留 data.json 舊值，不清成 null；
主來源 tenki.jp 成功數低於 7/13 時不寫檔並以非零狀態結束（workflow 不會 commit）。

停止日期：2027 年 3 月底雪季結束，自動更新只到 2027-03-31（日本時間）
全天為止。2027-04-01 00:00 JST 之後直接結束，不抓數據、不寫
data.json；workflow 排程仍會觸發但無變更可 commit，實質停止更新。
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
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
MIN_TENKI_SUCCESSES = 7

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

# 全部 14 個雪場的官方網站網址（每次執行寫入 officialUrl 供前端展開列直接開啟）。
OFFICIAL_URLS = {
    "iwappara": "https://iwa-ppara.com/",
    "kandatsu": "https://www.kandatsu.com/",
    "maiko": "https://www.maiko-resort.com/winter.html",
    "ishiuchi": "https://ishiuchi.or.jp/winter/",
    "gala": "https://gala.co.jp/winter/",
    "kagura": "https://www.princehotels.co.jp/ski/kagura/",
    "naeba": "https://www.princehotels.co.jp/ski/naeba/",
    "yuzawa-kogen": "https://www.yuzawakogen.com/",
    "naspa": "https://www.naspa.co.jp/ski/",
    "ipponsugi": "https://www.ipponsugi.net/",
    "yuzawa-nakazato": "https://www.yuzawa-nakazato.com/winter/",
    "nakazato-snow-wood": "https://www.angel-g.co.jp/",
    "yuzawa-park": "https://www.park-resort.com/ski/",
    "joetsu-kokusai": "https://jkokusai.co.jp/ski/gelande/",
}

# 靜態 HTML 可直接穩定抓取固定積雪欄位的 7 個官網。
OFFICIAL_SCRAPE_IDS = (
    "iwappara",
    "kandatsu",
    "maiko",
    "gala",
    "naspa",
    "yuzawa-nakazato",
    "joetsu-kokusai",
)

TOWN_HALL_URL = (
    "https://www.town.yuzawa.lg.jp/kurashinojoho/"
    "kurashi_tetsuzuki/3/3/3359.html"
)
E_YUZAWA_URL = "https://www.e-yuzawa.gr.jp/ski-print/"
SNOWJAPAN_URL = (
    "https://www.snowjapan.com/daily-snow-and-weather-reports/"
    "yuzawa-now-latest-report"
)

E_YUZAWA_NAMES = {
    "苗場スキー場": "naeba",
    "かぐらスキー場みつまたステーション": "kagura",
    "中里スノーウッドスキー場": "nakazato-snow-wood",
    "湯沢中里スノーリゾート": "yuzawa-nakazato",
    "湯沢パークスキー場": "yuzawa-park",
    "岩原スキー場": "iwappara",
    "神立スノーリゾート": "kandatsu",
    "NASPAスキーガーデン": "naspa",
    "一本杉スノーパーク": "ipponsugi",
    "湯沢高原スキー場": "yuzawa-kogen",
    "GALA湯沢スキー場": "gala",
}

SNOWJAPAN_NAMES = {
    "Iwappara": "iwappara",
    "Kandatsu Snow Resort": "kandatsu",
    "Maiko Snow Resort": "maiko",
    "Ishiuchi Maruyama": "ishiuchi",
    "GALA YUZAWA MOUNTAIN RESORT": "gala",
    "GALA YUZAWA MOUNTAIN FIELD": "gala",
    "GALA Yuzawa": "gala",
    "Kagura": "kagura",
    "Naeba": "naeba",
    "Yuzawa Kogen": "yuzawa-kogen",
    "NASPA Ski Garden": "naspa",
    "Ipponsugi Snow Park": "ipponsugi",
    "Yuzawa Nakazato Snow Resort": "yuzawa-nakazato",
    "Nakazato Snow Wood": "nakazato-snow-wood",
    "Yuzawa Park": "yuzawa-park",
    "Joetsu Kokusai": "joetsu-kokusai",
}

MONTHS_EN = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}

STATUS_MAP = [
    ("一部滑走可", "open"),
    ("全面滑走可", "open"),
    ("滑走可", "open"),
    ("一部可能", "open"),
    ("全面可能", "open"),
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


class TableExtractor(HTMLParser):
    """擷取 HTML 表格的各列文字（list[list[str]]）。"""

    def __init__(self):
        super().__init__()
        self.rows = []
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def html_to_text(html):
    parser = TextExtractor()
    parser.feed(html)
    text = " ".join(parser.parts)
    # 正規化負號：町役場頁用 U+2212（−1.9℃）、部分頁面用全形 －，
    # 統一轉 ASCII '-'，否則 regex 的 -? 認不到負溫度、會保留舊值。
    return text.replace("−", "-").replace("－", "-")


def fetch_html(url):
    last_error = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT}
            )
            with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
            try:
                return raw.decode(charset, errors="replace")
            except LookupError:
                return raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            last_error = exc
            if 400 <= exc.code < 500 and exc.code != 429:
                break
            if attempt < MAX_RETRIES:
                time.sleep(2 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001 - 記錄後重試
            last_error = exc
            if attempt < MAX_RETRIES:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch failed: {url}: {last_error}")


def fetch_text(url):
    return html_to_text(fetch_html(url))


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
        # 不預先清除 snowBaseCm，改於 main() 依山頂是否變動與補充來源結果決定保留或清除。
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
    expected_dates = [
        (today + timedelta(days=i)).isoformat() for i in range(1, 8)
    ]
    if (
        len(forecast) >= 7
        and [f["date"] for f in forecast[:7]] == expected_dates
    ):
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


def parse_e_yuzawa(html):
    """解析越後湯沢観光ナビ（ski-print）表格，回傳 {resort_id: {...}}。"""
    parser = TableExtractor()
    parser.feed(html)
    depth_idx, status_idx = 2, 4
    if parser.rows:
        for i, col in enumerate(parser.rows[0]):
            if "積雪" in col:
                depth_idx = i
            elif "滑走" in col or "状況" in col:
                status_idx = i
    min_cols = max(depth_idx, status_idx) + 1
    results = {}
    for row in parser.rows[1:]:
        if len(row) < min_cols:
            continue
        title = row[0]
        resort_id = None
        for ja_name, rid in E_YUZAWA_NAMES.items():
            if ja_name in title:
                resort_id = rid
                break
        if resort_id is None:
            continue
        entry = {}
        m_date = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", title)
        if m_date:
            try:
                entry["updatedDate"] = datetime(
                    int(m_date.group(1)),
                    int(m_date.group(2)),
                    int(m_date.group(3)),
                ).date()
            except ValueError:
                pass
        depth_str = row[depth_idx].strip()
        if re.fullmatch(r"\d+", depth_str):
            entry["snowDepthCm"] = int(depth_str)
        status_ja = row[status_idx].strip()
        if status_ja:
            entry["statusJa"] = status_ja
            for ja, code in STATUS_MAP:
                if ja in status_ja:
                    entry["status"] = code
                    break
        if entry:
            results[resort_id] = entry
    return results


def parse_snowjapan(text):
    """解析 SnowJapan Yuzawa Now 報表，回傳 (report_date, {resort_id: {...}})。"""
    report_date = None
    m_date = re.search(
        r"Yuzawa Now:\s*[A-Za-z]+\s+(\d{1,2})(?:st|nd|rd|th)\s+([A-Za-z]+)\s+(\d{4})",
        text,
    )
    if m_date:
        month = MONTHS_EN.get(m_date.group(2).lower())
        if month:
            try:
                report_date = datetime(
                    int(m_date.group(3)), month, int(m_date.group(1))
                ).date()
            except ValueError:
                pass

    start = text.find("Planned operations at individual ski areas")
    if start == -1:
        return report_date, {}
    section = text[start:]
    for stopper in (
        "Other ski areas in the region",
        "Ski areas in the region that",
        "Yuzawa Now 20",
    ):
        end = section.find(stopper)
        if end != -1:
            section = section[:end]
            break

    names_pattern = "|".join(
        re.escape(n) for n in sorted(SNOWJAPAN_NAMES, key=len, reverse=True)
    )
    matches = list(
        re.finditer(
            rf"(?:^|\s)({names_pattern})\s+(?:(Information from yesterday)\s+)?Official snow depth:",
            section,
        )
    )
    results = {}
    for idx, m in enumerate(matches):
        resort_id = SNOWJAPAN_NAMES[m.group(1)]
        is_stale = bool(m.group(2))
        block_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(section)
        block = section[m.end():block_end]
        planned = block.find("Planned operations:")
        planned_text = ""
        if planned != -1:
            planned_text = block[planned + len("Planned operations:"):].strip()
            depth_block = block[:planned]
        else:
            depth_block = block
        entry = {}
        m_top = re.search(r"Top:\s*(\d+)\s*cm", depth_block, re.I)
        m_base = re.search(r"Base:\s*(\d+)\s*cm", depth_block, re.I)
        if m_top:
            entry["snowTopCm"] = int(m_top.group(1))
        if m_base:
            entry["snowBaseCm"] = int(m_base.group(1))
        if not entry:
            m_single = re.match(r"\s*(\d+)\s*cm", depth_block, re.I)
            if m_single:
                entry["snowTopCm"] = int(m_single.group(1))
        if planned_text and not re.search(
            r"\b(plans?\s+to\s+open|unclear|closed|not\s+yet|tbc|tba)\b",
            planned_text,
            re.I,
        ):
            m_lifts = re.search(r"\b(\d+)\s+lifts?\b", planned_text, re.I)
            if m_lifts and int(m_lifts.group(1)) > 0:
                prefix = planned_text[max(0, m_lifts.start() - 12):m_lifts.start()]
                if not re.search(r"(?:number|no\.?)\s*$", prefix, re.I):
                    entry["liftsOpen"] = int(m_lifts.group(1))
            m_courses = re.search(r"\b(\d+)\s+courses?\b", planned_text, re.I)
            if m_courses and int(m_courses.group(1)) > 0:
                entry["coursesOpen"] = int(m_courses.group(1))
            if "liftsOpen" in entry or "coursesOpen" in entry:
                entry["plannedSummary"] = planned_text[:60]
        if entry:
            if is_stale:
                entry["stale"] = True
            results[resort_id] = entry
    return report_date, results


def parse_official(resort_id, text):
    """解析 7 個靜態 HTML 官網的固定積雪（與開放數）欄位；未公布回傳空 dict。"""
    result = {}
    if resort_id == "kandatsu":
        m = re.search(r"気象データ.*?積雪\s*(\d+)\s*cm", text)
        if m:
            result["snowTopCm"] = int(m.group(1))
        m_lift = re.search(r"リフト\s*[（(]\s*(\d+)\s*/\s*\d+\s*[）)]", text)
        if m_lift:
            result["liftsOpen"] = int(m_lift.group(1))
        m_course = re.search(r"コース\s*[（(]\s*(\d+)\s*/\s*\d+\s*[）)]", text)
        if m_course:
            result["coursesOpen"] = int(m_course.group(1))
    elif resort_id == "maiko":
        m = re.search(r"積雪\s*山頂\s*[:：]\s*(\d+)\s*cm", text)
        if m:
            result["snowTopCm"] = int(m.group(1))
        m_base = re.search(r"積雪.*?山麓\s*[:：]\s*(\d+)\s*cm", text)
        if m_base:
            result["snowBaseCm"] = int(m_base.group(1))
    elif resort_id == "joetsu-kokusai":
        m = re.search(r"積雪\s*[:：]?\s*(\d+)\s*cm", text)
        if m:
            result["snowTopCm"] = int(m.group(1))
    elif resort_id == "yuzawa-nakazato":
        m = re.search(r"気温\s*(?:-|-?[\d.]+)\s*℃\s*積雪\s*(\d+)\s*cm", text)
        if m:
            result["snowTopCm"] = int(m.group(1))
    elif resort_id == "iwappara":
        m = re.search(r"本日の天気\s*積雪\s*気温\s*(\d+)\s*cm", text)
        if m:
            result["snowTopCm"] = int(m.group(1))
    elif resort_id in ("gala", "naspa"):
        m = re.search(r"積雪\s*(\d+)\s*cm\s*雪質", text)
        if m:
            result["snowTopCm"] = int(m.group(1))
    return result


def should_stop(now_jst):
    """2027-04-01 00:00 JST 之後回傳 True（雪季結束，停止更新）。"""
    return now_jst >= STOP_AT_JST


def fetch_tenki_all(resort_ids, today):
    """同網域禮貌序列抓取 tenki.jp，最後一筆抓完後不再多餘 sleep。"""
    target_ids = [rid for rid in resort_ids if TENKI_IDS.get(rid) is not None]
    results = {}
    failures = []
    for idx, rid in enumerate(target_ids):
        tenki_id = TENKI_IDS[rid]
        url = f"https://tenki.jp/season/ski/4/18/{tenki_id}/"
        try:
            parsed = parse_tenki(fetch_text(url), today)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{rid}: {exc}")
        else:
            if not parsed:
                failures.append(f"{rid}: 解析無結果，保留舊值")
            else:
                results[rid] = (url, parsed)
        if idx < len(target_ids) - 1:
            time.sleep(REQUEST_INTERVAL_SEC)
    return results, failures


def fetch_e_yuzawa_source():
    try:
        return parse_e_yuzawa(fetch_html(E_YUZAWA_URL)), None
    except Exception as exc:  # noqa: BLE001
        return None, f"e-yuzawa: {exc}"


def fetch_official_source(rid):
    url = OFFICIAL_URLS.get(rid)
    if not url:
        return rid, None, None
    try:
        return rid, parse_official(rid, fetch_text(url)), None
    except Exception as exc:  # noqa: BLE001
        return rid, None, f"official:{rid}: {exc}"


def fetch_snowjapan_source():
    try:
        return parse_snowjapan(fetch_text(SNOWJAPAN_URL)), None
    except Exception as exc:  # noqa: BLE001
        return None, f"snowjapan: {exc}"


def fetch_town_hall_source():
    try:
        return parse_town_hall(fetch_text(TOWN_HALL_URL)), None
    except Exception as exc:  # noqa: BLE001
        return None, f"townHall: {exc}"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="更新越後湯澤積雪情報 data.json（不同網域並發抓取，tenki.jp 同網域序列抓取）。"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="執行完整抓取與合併流程，但不寫回 data.json。",
    )
    parser.add_argument(
        "--only",
        metavar="TARGETS",
        help=(
            "僅抓取指定來源（自動不寫回 data.json，以 JSON 輸出解析結果與耗時）。"
            "支援：tenki、tenki:<resort_id>、e-yuzawa、official、official:<resort_id>、"
            "snowjapan、townhall，可用逗號分隔多項。"
        ),
    )
    return parser.parse_args(argv)


def run_only(targets_raw, today, started_at):
    targets = [t.strip() for t in targets_raw.split(",") if t.strip()]
    if not targets:
        print("ERROR --only 需要至少一個目標", file=sys.stderr)
        return 2

    tenki_ids = []
    official_ids = []
    want_ey = False
    want_sj = False
    want_town = False
    for target in targets:
        if target == "tenki":
            for rid in TENKI_IDS:
                if rid not in tenki_ids:
                    tenki_ids.append(rid)
        elif target.startswith("tenki:"):
            rid = target.split(":", 1)[1].strip()
            if rid not in TENKI_IDS:
                print(f"ERROR 未知的 tenki 雪場 id: {rid}", file=sys.stderr)
                return 2
            if rid not in tenki_ids:
                tenki_ids.append(rid)
        elif target == "e-yuzawa":
            want_ey = True
        elif target == "official":
            for rid in OFFICIAL_SCRAPE_IDS:
                if rid not in official_ids:
                    official_ids.append(rid)
        elif target.startswith("official:"):
            rid = target.split(":", 1)[1].strip()
            if rid not in OFFICIAL_SCRAPE_IDS:
                print(f"ERROR 不支援官網直抓的雪場 id: {rid}", file=sys.stderr)
                return 2
            if rid not in official_ids:
                official_ids.append(rid)
        elif target == "snowjapan":
            want_sj = True
        elif target == "townhall":
            want_town = True
        else:
            print(f"ERROR 不支援的 --only 目標: {target}", file=sys.stderr)
            return 2

    output = {}
    errors = []
    max_workers = max(
        1,
        (1 if tenki_ids else 0)
        + (1 if want_ey else 0)
        + len(official_ids)
        + (1 if want_sj else 0)
        + (1 if want_town else 0),
    )
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        tenki_fut = (
            executor.submit(fetch_tenki_all, tenki_ids, today) if tenki_ids else None
        )
        ey_fut = executor.submit(fetch_e_yuzawa_source) if want_ey else None
        official_futs = {
            rid: executor.submit(fetch_official_source, rid) for rid in official_ids
        }
        sj_fut = executor.submit(fetch_snowjapan_source) if want_sj else None
        town_fut = executor.submit(fetch_town_hall_source) if want_town else None

        if tenki_fut is not None:
            tenki_res, tenki_err = tenki_fut.result()
            output["tenki"] = {rid: parsed for rid, (_, parsed) in tenki_res.items()}
            errors.extend(tenki_err)
        if ey_fut is not None:
            ey_map, ey_err = ey_fut.result()
            if ey_err:
                errors.append(ey_err)
            else:
                output["e-yuzawa"] = ey_map
        if official_futs:
            official_out = {}
            for rid in official_ids:
                _, parsed, err = official_futs[rid].result()
                if err:
                    errors.append(err)
                else:
                    official_out[rid] = parsed
            output["official"] = official_out
        if sj_fut is not None:
            sj_res, sj_err = sj_fut.result()
            if sj_err:
                errors.append(sj_err)
            elif sj_res:
                sj_date, sj_map = sj_res
                output["snowjapan"] = {
                    "reportDate": sj_date.isoformat() if sj_date else None,
                    "resorts": sj_map,
                }
        if town_fut is not None:
            town, town_err = town_fut.result()
            if town_err:
                errors.append(town_err)
            else:
                output["townhall"] = town

    elapsed = time.monotonic() - started_at
    payload = {
        "elapsedSec": round(elapsed, 2),
        "results": output,
        "errors": errors,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return 0


def main(argv=None):
    args = parse_args(argv)
    started_at = time.monotonic()
    now_jst = datetime.now(JST)
    if should_stop(now_jst) and not args.only:
        print(
            f"stopped: {now_jst.strftime('%Y-%m-%d %H:%M')} JST 已過 "
            "2027-03-31，雪季結束，不抓數據、不寫 data.json"
        )
        return 0
    today = now_jst.date()
    if args.only:
        return run_only(args.only, today, started_at)

    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    successes = []
    failures = []
    resorts_by_id = {r["id"]: r for r in data["resorts"]}
    resort_ids = [r["id"] for r in data["resorts"]]
    tenki_top_ids = set()
    tenki_success_count = 0
    prev_top_by_id = {r["id"]: r.get("snowTopCm") for r in data["resorts"]}
    base_updated_ids = set()
    resort_sources = {r["id"]: [] for r in data["resorts"]}

    def add_source(rid, label, url):
        items = resort_sources[rid]
        if not any(s["url"] == url for s in items):
            items.append({"label": label, "url": url})

    # 並發抓取不同網域來源；tenki.jp 同網域內部仍維持禮貌序列抓取與間隔。
    with ThreadPoolExecutor(max_workers=12) as executor:
        tenki_fut = executor.submit(fetch_tenki_all, resort_ids, today)
        ey_fut = executor.submit(fetch_e_yuzawa_source)
        official_futs = {
            rid: executor.submit(fetch_official_source, rid)
            for rid in OFFICIAL_SCRAPE_IDS
        }
        sj_fut = executor.submit(fetch_snowjapan_source)
        town_fut = executor.submit(fetch_town_hall_source)

        tenki_results, tenki_failures = tenki_fut.result()
        ey_map, ey_err = ey_fut.result()
        official_results = {
            rid: official_futs[rid].result() for rid in OFFICIAL_SCRAPE_IDS
        }
        sj_result, sj_err = sj_fut.result()
        town_result, town_err = town_fut.result()

    # 以下於主執行緒嚴格依原本順序合併，確保資料覆寫優先序與語意不變。
    failures.extend(tenki_failures)
    for resort in data["resorts"]:
        rid = resort["id"]
        resort["liveCamUrl"] = LIVE_CAM_URLS.get(rid)
        resort["officialUrl"] = OFFICIAL_URLS.get(rid)
        if rid not in tenki_results:
            continue
        url, parsed = tenki_results[rid]
        forecast = parsed.pop("forecast", None)
        published = parsed.pop("forecastPublishedAtJst", None)
        if "snowTopCm" in parsed:
            tenki_top_ids.add(rid)
        resort.update(parsed)
        resort["sourceUrl"] = url
        add_source(rid, "tenki.jp", url)
        if rid == "iwappara" and forecast:
            data["forecast"] = forecast
            data["forecastSourceUrl"] = url
        if rid == "iwappara" and published:
            data["forecastPublishedAtJst"] = published
        successes.append(rid)
        tenki_success_count += 1

    # 補充來源 1：越後湯沢観光ナビ（補開幕前積雪、清晨更新與中里スノーウッド狀態）
    if ey_err:
        failures.append(ey_err)
    elif ey_map:
        for rid, entry in ey_map.items():
            resort = resorts_by_id.get(rid)
            if resort is None:
                continue
            if rid == "nakazato-snow-wood":
                if "status" in entry:
                    resort["status"] = entry["status"]
                if "statusJa" in entry:
                    resort["note"] = f"越後湯沢観光ナビ 狀況：{entry['statusJa']}"
                if "snowDepthCm" in entry:
                    resort["snowTopCm"] = entry["snowDepthCm"]
                resort["sourceUrl"] = E_YUZAWA_URL
                add_source(rid, "越後湯沢観光ナビ", E_YUZAWA_URL)
                continue
            if "snowDepthCm" in entry and (
                rid not in tenki_top_ids
                or (entry.get("updatedDate") == today and now_jst.hour < 9)
            ):
                resort["snowTopCm"] = entry["snowDepthCm"]
                add_source(rid, "越後湯沢観光ナビ", E_YUZAWA_URL)
            if (
                entry.get("updatedDate") == today
                and entry.get("status") == "open"
                and resort.get("status") == "delayed"
            ):
                resort["status"] = "open"
                if entry.get("statusJa"):
                    resort["note"] = f"越後湯沢観光ナビ 狀況：{entry['statusJa']}"
                add_source(rid, "越後湯沢観光ナビ", E_YUZAWA_URL)
        successes.append("e-yuzawa")
    else:
        failures.append("e-yuzawa: 解析無結果，略過補充")

    # 補充來源 2：7 個靜態 HTML 雪場官網（官網數據優先覆寫積雪／神立開放數）
    official_ok = []
    official_top_ids = set()
    official_lifts_ids = set()
    official_courses_ids = set()
    for rid in OFFICIAL_SCRAPE_IDS:
        resort = resorts_by_id.get(rid)
        url = OFFICIAL_URLS.get(rid)
        if resort is None or not url:
            continue
        _, parsed, err = official_results[rid]
        if err:
            failures.append(err)
            continue
        if parsed:
            if "snowTopCm" in parsed:
                official_top_ids.add(rid)
            if "snowBaseCm" in parsed:
                base_updated_ids.add(rid)
            if "liftsOpen" in parsed:
                official_lifts_ids.add(rid)
            if "coursesOpen" in parsed:
                official_courses_ids.add(rid)
            resort.update(parsed)
            if resort.get("status") == "delayed" and (
                (parsed.get("liftsOpen") or 0) > 0
                or (parsed.get("coursesOpen") or 0) > 0
            ):
                resort["status"] = "open"
            add_source(rid, "官網", url)
            official_ok.append(rid)
    if official_ok:
        successes.append(f"official({','.join(official_ok)})")

    # 補充來源 3：SnowJapan Yuzawa Now（補各雪場官網查證的山麓/山頂雙積雪）
    # 僅在當日報表，或報表山頂值與目前 snowTopCm 一致時套用 snowBaseCm，避免新舊錯配。
    if sj_err:
        failures.append(sj_err)
    elif sj_result:
        sj_date, sj_map = sj_result
        if sj_map:
            is_today = sj_date == today
            for rid, entry in sj_map.items():
                resort = resorts_by_id.get(rid)
                if resort is None:
                    continue
                entry_is_today = is_today and not entry.get("stale")
                sj_top = entry.get("snowTopCm")
                sj_base = entry.get("snowBaseCm")
                used_sj = False
                if (
                    entry_is_today
                    and sj_top is not None
                    and rid not in official_top_ids
                    and (rid not in tenki_top_ids or now_jst.hour < 9)
                ):
                    resort["snowTopCm"] = sj_top
                    used_sj = True
                if sj_base is not None and (
                    (entry_is_today and (sj_top is None or resort.get("snowTopCm") == sj_top))
                    or (sj_top is not None and resort.get("snowTopCm") == sj_top)
                ):
                    resort["snowBaseCm"] = sj_base
                    base_updated_ids.add(rid)
                    used_sj = True
                sj_lifts = entry.get("liftsOpen")
                sj_courses = entry.get("coursesOpen")
                if entry_is_today and (sj_lifts or sj_courses):
                    if sj_lifts is not None and rid not in official_lifts_ids:
                        resort["liftsOpen"] = sj_lifts
                        used_sj = True
                    if sj_courses is not None and rid not in official_courses_ids:
                        resort["coursesOpen"] = sj_courses
                        used_sj = True
                    if resort.get("status") == "delayed":
                        resort["status"] = "open"
                        if entry.get("plannedSummary"):
                            resort["note"] = f"SnowJapan：{entry['plannedSummary']}"
                        used_sj = True
                if used_sj:
                    add_source(rid, "SnowJapan", SNOWJAPAN_URL)
            successes.append("snowjapan")
        else:
            failures.append("snowjapan: 解析無結果，略過補充")
    else:
        failures.append("snowjapan: 解析無結果，略過補充")

    # 山頂積雪變動且補充來源未提供新山麓值時，才清除舊山麓值，避免新舊錯配。
    for resort in data["resorts"]:
        rid = resort["id"]
        if (
            rid not in base_updated_ids
            and resort.get("snowTopCm") != prev_top_by_id.get(rid)
        ):
            resort["snowBaseCm"] = None

    for resort in data["resorts"]:
        if resort_sources[resort["id"]]:
            resort["sources"] = resort_sources[resort["id"]]

    if town_err:
        failures.append(town_err)
    elif town_result:
        data.setdefault("townHall", {}).update(town_result)
        successes.append("townHall")
    else:
        failures.append("townHall: 解析無結果，保留舊值")

    for line in failures:
        print(f"WARN {line}", file=sys.stderr)
    print(f"updated: {', '.join(successes) if successes else '(none)'}")

    elapsed = time.monotonic() - started_at
    if tenki_success_count < MIN_TENKI_SUCCESSES:
        print(
            f"ERROR tenki.jp successes {tenki_success_count}/{len(TENKI_IDS)} "
            f"below threshold {MIN_TENKI_SUCCESSES}; data.json unchanged",
            file=sys.stderr,
        )
        print(f"elapsed={elapsed:.1f}s")
        return 1

    data["asOfJst"] = now_jst.strftime("%Y-%m-%d %H:%M")
    if args.dry_run:
        print(f"dry-run: data.json unchanged (asOfJst={data['asOfJst']} JST)")
        print(f"elapsed={elapsed:.1f}s")
        return 0

    DATA_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"asOfJst={data['asOfJst']} JST")
    print(f"elapsed={elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
