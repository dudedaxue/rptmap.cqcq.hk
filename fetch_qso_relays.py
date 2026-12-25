import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple
from bs4 import BeautifulSoup  # pip install beautifulsoup4

BASE_HOST = "https://www.qso.cc"
LIST_URL = "https://www.qso.cc/zh-CN/relays"
OUTPUT_FILE = "relays_full.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
}

ID_RE = re.compile(r"#(\d+)")
GRID_RE = re.compile(r"\b([A-R]{2}\d{2}[A-Za-z]{2})\b")
COORD_RE = re.compile(
    r"([0-9]+(?:\.[0-9]+)?)\s*°\s*([NS])\s*,\s*([0-9]+(?:\.[0-9]+)?)\s*°\s*([EW])",
    re.I,
)
FREQ_RE = re.compile(r"(\d{2,4}\.\d{3,4})")
OFFSET_RE = re.compile(r"([+\-−]?\d+(?:\.\d+)?\s*MHz)", re.I)
TONE_RE = re.compile(r"(\d{2,3}\.\d)")


def clean_name(raw: str) -> str:
    """去掉国旗/前缀空白以及 # 及其后面的所有内容"""
    text = raw.lstrip("🇨🇳").strip()
    text = re.sub(r"\s*#.*$", "", text).strip()
    return text


def wgs84_to_gcj02(lon: float, lat: float) -> Tuple[float, float]:
    """WGS-84 转 GCJ-02（供高德/国内卫星瓦片对齐）"""
    a = 6378245.0
    ee = 0.00669342162296594323

    def _tlat(x: float, y: float) -> float:
        r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
        r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
        r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
        r += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
        return r

    def _tlon(x: float, y: float) -> float:
        r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
        r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
        r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
        r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
        return r

    dlat = _tlat(lon - 105.0, lat - 35.0)
    dlon = _tlon(lon - 105.0, lat - 35.0)
    rad_lat = lat / 180.0 * math.pi
    magic = 1.0 - ee * math.sin(rad_lat) ** 2
    sm = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a * (1.0 - ee)) / (magic * sm) * math.pi)
    dlon = (dlon * 180.0) / (a / sm * math.cos(rad_lat) * math.pi)
    return round(lon + dlon, 6), round(lat + dlat, 6)


def http_get(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def find_field_value(lines: List[str], keywords: List[str], pattern: re.Pattern) -> Optional[str]:
    """在标签行自身或下一行里提取匹配值"""
    for i, line in enumerate(lines):
        if any(k in line for k in keywords):
            m = pattern.search(line)
            if m:
                return m.group(1)
            if i + 1 < len(lines):
                m2 = pattern.search(lines[i + 1])
                if m2:
                    return m2.group(1)
    return None


def parse_detail_html(html: str, relay_id: Optional[int]) -> Dict:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text("\n", strip=True)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    joined = " | ".join(lines)

    if relay_id is None:
        id_m = ID_RE.search(joined)
        if id_m:
            relay_id = int(id_m.group(1))

    # 名称（优先取 h1，否则取 #ID 前一行），并去除 # 及后面内容
    name = ""
    h1 = soup.find("h1")
    if h1:
        name = clean_name(h1.get_text(" ", strip=True))
    if not name and relay_id is not None:
        tag = f"#{relay_id}"
        for i, ln in enumerate(lines):
            if ln == tag and i > 0:
                name = clean_name(lines[i - 1])
                break

    grid_m = GRID_RE.search(joined)
    grid = grid_m.group(1) if grid_m else None

    wgs84 = None
    gcj02 = None
    coord_m = COORD_RE.search(joined)
    if coord_m:
        lat = float(coord_m.group(1))
        if coord_m.group(2).upper() == "S":
            lat = -lat
        lon = float(coord_m.group(3))
        if coord_m.group(4).upper() == "W":
            lon = -lon
        wgs84 = [round(lon, 6), round(lat, 6)]
        glon, glat = wgs84_to_gcj02(lon, lat)
        gcj02 = [glon, glat]

    uplink = find_field_value(lines, ["上行频率", "上行"], FREQ_RE)
    downlink = find_field_value(lines, ["下行频率", "下行"], FREQ_RE)
    offset = find_field_value(lines, ["频差", "OFFSET"], OFFSET_RE)
    tx_ctcss = find_field_value(lines, ["发射 CTCSS", "发射CTCSS", "上行亚音"], TONE_RE)
    rx_ctcss = find_field_value(lines, ["接收 CTCSS", "接收CTCSS", "下行亚音"], TONE_RE)

    return {
        "id": relay_id,
        "name": name,
        "grid": grid,
        "wgs84": wgs84,
        "gcj02": gcj02,
        "uplink_mhz": uplink,
        "downlink_mhz": downlink,
        "offset": offset,
        "tx_ctcss": tx_ctcss,
        "rx_ctcss": rx_ctcss,
    }


def collect_detail_targets(max_pages: int = 30) -> List[Tuple[int, str]]:
    targets = []
    seen_ids = set()

    for page in range(1, max_pages + 1):
        list_url = LIST_URL if page == 1 else f"{LIST_URL}?{urllib.parse.urlencode({'page': page})}"
        print(f"[列表] 正在抓取第 {page} 页: {list_url}")
        html = http_get(list_url)
        soup = BeautifulSoup(html, "html.parser")

        page_found = 0
        for a in soup.select('a[href*="/relays/"]'):
            href = a.get("href", "")
            m = re.search(r"/relays/(\d+)", href)
            if not m:
                continue
            rid = int(m.group(1))
            if rid not in seen_ids:
                seen_ids.add(rid)
                full_url = urllib.parse.urljoin(BASE_HOST, href).split("#")[0]
                targets.append((rid, full_url))
                page_found += 1

        if page_found == 0:
            print(f"[列表] 第 {page} 页未发现新详情链接，停止翻页。")
            break
        time.sleep(1.0)

    return targets


def load_cache(path: str) -> Dict[int, Dict]:
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        items = json.load(f)
    cache = {}
    for item in items:
        rid = item.get("id")
        if rid is not None:
            item["name"] = clean_name(item.get("name", ""))
            item.pop("url", None)
            cache[int(rid)] = item
    return cache


def save_cache(path: str, cache: Dict[int, Dict]) -> None:
    items = sorted(cache.values(), key=lambda x: (x["id"] is None, x["id"] or 0))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def main() -> None:
    cache = load_cache(OUTPUT_FILE)
    targets = collect_detail_targets()
    print(f"共收集到 {len(targets)} 个中继台，本地缓存已有 {len(cache)} 条。")

    for idx, (rid, url) in enumerate(targets, start=1):
        if rid in cache:
            continue
        try:
            print(f"[{idx}/{len(targets)}] 抓取详情 ID={rid}")
            html = http_get(url)
            record = parse_detail_html(html, rid)
            cache[rid] = record
            if idx % 10 == 0:
                save_cache(OUTPUT_FILE, cache)
            time.sleep(0.8)
        except Exception as e:
            print(f"  -> 失败: {e}")

    save_cache(OUTPUT_FILE, cache)
    print(f"全部完成，共写入 {len(cache)} 条记录到 {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
