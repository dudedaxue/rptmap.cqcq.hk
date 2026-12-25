# APRS BY 呼号抓取与卫星图展示

## 文件说明
- `fetch_by_aprs.py`：从 APRS-IS (`rotate.aprs2.net:14580`) 抓取 `BY` 前缀呼号并转换为 GCJ-02，输出 `by_stations.json`。
- `index.html`：Leaflet + 卫星瓦片页面（免高德 JS API Key），自动读取同目录 `by_stations.json`。
- `index_amap.html`：高德地图 JS API v2 官方版本（需填入自己的 Key 和安全密钥）。

## 使用步骤
1. 安装依赖：
   ```bash
   pip install aprslib
   ```
2. 抓取数据：
   ```bash
   python fetch_by_aprs.py
   ```
3. 启动本地静态服务：
   ```bash
   python -m http.server 8000
   ```
4. 浏览器打开 `http://localhost:8000` 即可查看。
