import json
import math
import socket
import time
from datetime import datetime, timezone
from typing import Dict, List, Tuple
import aprslib

APRS_IS_HOST = "rotate.aprs2.net"
APRS_IS_PORT = 14580
CALLSIGN = "N0CALL"          # 只读监听可用任意占位呼号
FILTER = "p/BY"              # 过滤呼号前缀为 BY 的台站
DURATION_SECONDS = 25        # 抓包时长（秒），可按需调大


def wgs84_to_gcj02(lon: float, lat: float) -> Tuple[float, float]:
    """WGS-84 转 GCJ-02（供高德地图标注对齐）"""
    a = 6378245.0
    ee = 0.00669342162296594323

    def _transform_lat(x: float, y: float) -> float:
        ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
        ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
        ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
        return ret

    def _transform_lon(x: float, y: float) -> float:
        ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
        ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
        ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
        ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
        return ret

    d_lat = _transform_lat(lon - 105.0, lat - 35.0)
    d_lon = _transform_lon(lon - 105.0, lat - 35.0)
    rad_lat = lat / 180.0 * math.pi
    magic = math.sin(rad_lat)
    magic = 1 - ee * magic * magic
    sqrt_magic = math.sqrt(magic)
    d_lat = (d_lat * 180.0) / ((a * (1 - ee)) / (magic * sqrt_magic) * math.pi)
    d_lon = (d_lon * 180.0) / (a / sqrt_magic * math.cos(rad_lat) * math.pi)
    return round(lon + d_lon, 6), round(lat + d_lat, 6)


def fetch_by_stations(duration: int = DURATION_SECONDS) -> List[Dict]:
    stations: Dict[str, Dict] = {}
    deadline = time.monotonic() + duration

    with socket.create_connection((APRS_IS_HOST, APRS_IS_PORT), timeout=15) as sock:
        sock.settimeout(2.0)
        login = f"user {CALLSIGN} pass -1 vers py-by-map 1.0 filter {FILTER}\r\n"
        sock.sendall(login.encode("ascii"))

        buf = ""
        while time.monotonic() < deadline:
            try:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk.decode("latin-1", errors="ignore")
            except socket.timeout:
                continue

            while "\r\n" in buf:
                line, buf = buf.split("\r\n", 1)
                if not line or line.startswith("#"):
                    continue
                try:
                    pkt = aprslib.parse(line)
                except Exception:
                    continue

                callsign = (pkt.get("from") or "").upper()
                if not callsign.startswith("BY"):
                    continue
                if "latitude" not in pkt or "longitude" not in pkt:
                    continue

                lat = float(pkt["latitude"])
                lon = float(pkt["longitude"])
                gcj_lon, gcj_lat = wgs84_to_gcj02(lon, lat)

                stations[callsign] = {
                    "callsign": callsign,
                    "wgs84": [round(lon, 6), round(lat, 6)],
                    "gcj02": [gcj_lon, gcj_lat],
                    "symbol": pkt.get("symbol", ""),
                    "comment": pkt.get("comment", ""),
                    "updated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }

    return sorted(stations.values(), key=lambda x: x["callsign"])


if __name__ == "__main__":
    data = fetch_by_stations()
    with open("by_stations.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"抓取完成，共 {len(data)} 个 BY 呼号，已写入 by_stations.json")
