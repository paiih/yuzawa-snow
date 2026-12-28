# 越後湯澤積雪情報

越後湯澤周邊 14 個雪場的積雪情報公開頁：狀態、山麓/山頂積雪、24 小時降雪、開放雪道、未來 3 日/7 日預測降雪、官方即時影像連結。
公開頁：https://paiih.github.io/yuzawa-snow/

- `index.html`：版面，讀取 `data.json` 渲染（引用 `assets/` 靜態橫幅圖檔）。
- `assets/`：`banner.webp`、`banner-wide.webp` 雪山夜景橫幅圖檔（原內嵌於 `index.html` 的 Base64 已抽離，縮減檔案體積並改善瀏覽器快取）。
- `data.json`：雪況快照數據。
- `update_snow.py`：抓取程式（Python 標準函式庫，無額外依賴；不同網域並發抓取，`tenki.jp` 同網域維持序列間隔；另支援 `--dry-run` 與 `--only <targets>` 除錯參數）。
- `.github/workflows/update-snow.yml`：透過 `workflow_dispatch` 觸發（由外部排程如 cron-job.org 於每日 JST 08:30 / 11:30 / 18:30 / 21:30 呼叫 GitHub API 準時觸發，或於 repo 的 Actions 分頁手動 Run workflow），避免 GitHub Actions 內建 `schedule` 的排程延遲；每次成功抓取會更新 `asOfJst` 並 commit（2027-04-01 後停止寫檔）。
- 自動更新只到 **2027-03-31**（日本時間）全天為止：2027 年 3 月底雪季結束，`update_snow.py` 在 2027-04-01 00:00 JST 之後直接結束、不抓數據、不寫 `data.json`。排程之後若仍觸發但無變更可 commit（空跑）；要完全停用可停用外部排程或到 repo 的 Actions 分頁選「Update snow data」→「···」→ Disable workflow。

## 資料來源

- [tenki.jp](https://tenki.jp/season/ski/category/4/18/)（日本気象協会）各雪場頁：狀態、積雪（tenki.jp 僅提供單一積雪值，對應山頂／最大積雪，寫入 `snowTopCm`）、過去 24 小時降雪、今日高低溫、未來 3 日/7 日預測降雪合計、纜車/雪道總數；岩原未來 7 日預測表同出自 tenki.jp。
- [越後湯沢観光ナビ](https://www.e-yuzawa.gr.jp/ski-print/)：補充湯澤町內 11 個雪場的清晨官方回報積雪、開幕前積雪，以及中里スノーウッド的營業狀態。
- 各雪場官方網站（靜態 HTML 可直抓之 7 場：岩原、神立、舞子、GALA、NASPA、湯沢中里、上越国際）：補充官網最新積雪量（神立另補開放纜車／雪道數、舞子若公布山麓值一併補上）；失敗時自動略過、不影響更新。かぐら／苗場因西武プリンス官網設有防爬蟲機制，維持透過 tenki.jp、越後湯沢観光ナビ與 SnowJapan 取得。全部 14 場官方網址定義於 `update_snow.py` 的 `OFFICIAL_URLS`，每次執行寫入 `officialUrl` 供展開詳情列直接開啟。
- [SnowJapan Yuzawa Now](https://www.snowjapan.com/daily-snow-and-weather-reports/yuzawa-now-latest-report)：補充每日查證各雪場官網後發布的山麓／山頂雙積雪（僅在當日報表或山頂值與當前 `snowTopCm` 一致時寫入 `snowBaseCm`，避免新舊資料錯配）。註：西武プリンス官網因設有防爬蟲機制，改透過此來源間接取得かぐら／苗場官方山麓值。
- [湯澤町役場積雪情報](https://www.town.yuzawa.lg.jp/kurashinojoho/kurashi_tetsuzuki/3/3/3359.html)：積雪、今日降雪、本季最高、氣溫、天氣、觀測時間。
- 抓取或解析失敗的欄位保留舊值，不清成 null；主來源 tenki.jp 成功數低於 7/13 時不寫檔並以非零結束（不 commit）。
- 未公布欄位以 null 表示，頁面顯示 —；「山麓/頂」欄同時有山麓與山頂時顯示 `山麓/頂 cm`，僅有單一數值時顯示單一數值。影像欄只放各雪場官方 live camera 連結（定義於 `update_snow.py` 的 `LIVE_CAM_URLS`，每次執行自動套用），查不到官方連結的雪場為 null。

## 修正紀錄（Changelog）

日期皆以日本時間（JST）為準，僅列出功能與資料結構變更（不含排程自動雪況快照 commit）。

### 2026-12-28
- **頁面所有時間顯示統一標示 JST 並補充外部排程紀錄**（解決 [#15](https://github.com/paiih/yuzawa-snow/issues/15)）：
  - `index.html` 的 `mdhm()` 格式化函式於有效時間後補上 `JST`（缺值維持 `—`），使町役場觀測與岩原預測（tenki.jp）的「官方最後更新」與頂部 `asOfJst` 一致標示 `JST`。
  - `README.md` 補充外部排程實際執行時段（自 `2026-12-27 08:30 JST` 起每日 `08:30 / 11:30 / 18:30 / 21:30 JST`）。

### 2026-12-27
- **優化維護效率與抓取速度**（解決 [#13](https://github.com/paiih/yuzawa-snow/issues/13)）：
  - 將 `index.html` 內嵌的兩張 Base64 WebP 橫幅圖抽離為 `assets/banner.webp` 與 `assets/banner-wide.webp`，`index.html` 由約 198 KB 縮減至約 14 KB。
  - `update_snow.py` 改以標準庫 `ThreadPoolExecutor` 並發抓取不同網域來源（`tenki.jp` 同網域維持禮貌序列抓取與間隔），並保持原有合併優先序與語意。
  - `update_snow.py` 新增 `--dry-run` 與 `--only <targets>` 除錯參數（支援 `tenki`、`tenki:<id>`、`e-yuzawa`、`official`、`official:<id>`、`snowjapan`、`townhall`），並印出總耗時。
- **補解析 SnowJapan 開放纜車／雪道數與開幕狀態**（[#12](https://github.com/paiih/yuzawa-snow/pull/12)）：
  - `update_snow.py` 的 `parse_snowjapan()` 補抓 `Planned operations:` 明確的開放纜車／雪道數，當日報表有開放數時單向將 `delayed` 升為 `open`（補齊不在越後湯沢観光ナビ名單內的南魚沼雪場，如石打丸山）。
  - 修正 SnowJapan `Information from yesterday` 區塊切分、`Other ski areas in the region` 結尾截斷，以及 `GALA YUZAWA MOUNTAIN RESORT` 名稱對應。
- **提升資料可靠性與開幕狀態即時性**（[#11](https://github.com/paiih/yuzawa-snow/pull/11)，解決 [#10](https://github.com/paiih/yuzawa-snow/issues/10)）：
  - `update_snow.py` 新增主來源 `tenki.jp` 成功門檻（低於 `7/13` 不寫檔並回傳非零，避免 `asOfJst` 掩蓋大範圍抓取失敗）。
  - 不再每輪預先清除 `snowBaseCm`：僅在山頂積雪變動且補充來源未提供新山麓值時清除，避免補充來源暫時失敗洗掉舊山麓值。
  - 支援單向開幕狀態升級（`delayed → open`）：越後湯沢観光ナビ當日標示可滑走，或官網抓到開放纜車／雪道數 `> 0` 時即升為營業中，不覆寫 `suspended`。
  - `fetch_html` 改依 HTTP `charset` 解碼（預設 UTF-8）且 4xx（非 429）不重試；`parse_tenki` 驗證未來 7 日預測日期連續才寫入。
- **消除展開詳情列官網連結重複顯示**（[#9](https://github.com/paiih/yuzawa-snow/pull/9)）：
  - `index.html` 展開詳情列改為僅在 `sources` 未包含官網時顯示「官方網站 ↗」，已於「來源」列出「官網」的雪場不再重複顯示。

### 2026-12-26
- **補抓 7 個重點雪場官網積雪並加入 14 場官網連結**（[#8](https://github.com/paiih/yuzawa-snow/pull/8)）：
  - `update_snow.py` 新增 `OFFICIAL_URLS`（14 場官方網址）與 `parse_official()`，直抓岩原、神立、舞子、GALA、NASPA、湯沢中里、上越国際 7 場官網最新積雪（神立另補開放纜車／雪道數），並將「官網」寫入動態 `sources`。
  - `index.html` 展開詳情列新增「官方網站 ↗」連結。
- **改由外部排程觸發 `workflow_dispatch`，移除延遲的內建 `schedule`**（[#7](https://github.com/paiih/yuzawa-snow/pull/7)）：
  - 移除 `.github/workflows/update-snow.yml` 的 `schedule:`（因 GitHub Actions 內建 cron 尖峰延遲達 4～7.5 小時），保留 `workflow_dispatch:` 供外部排程（如 cron-job.org）準時呼叫。
  - 同步更新 `README.md` 觸發說明。
- **主表表頭改回「山麓/頂」並統一詳情列單值顯示**（[#6](https://github.com/paiih/yuzawa-snow/pull/6)）：
  - `index.html` 表頭改回「山麓/頂」使 `20/40 cm` 一眼明瞭，無區分山麓/頂之雪場在主表與展開詳情列皆顯示單一數值（如 `10 cm`／`積雪 10 cm`），不出現 `—/`。
- **展開詳情列動態顯示實際資料來源**（[#5](https://github.com/paiih/yuzawa-snow/pull/5)）：
  - `update_snow.py` 依各雪場實際參與更新的來源動態寫入 `sources` 清單，並將中里スノーウッド `sourceUrl` 同步更新為越後湯沢観光ナビ。
  - `index.html` 展開詳情列改以可點擊的精簡來源名稱呈現（如 `tenki.jp、越後湯沢観光ナビ、SnowJapan`）。
- **補充山麓／清晨官方積雪來源與前端智慧顯示**（[#4](https://github.com/paiih/yuzawa-snow/pull/4)）：
  - `update_snow.py` 新增越後湯沢観光ナビ（補清晨積雪、開幕前積雪與中里スノーウッド狀態）與 SnowJapan Yuzawa Now（補各雪場官網山麓積雪 `snowBaseCm`，含防新舊錯配守衛）。
  - `index.html` 主表改為「積雪」欄智慧顯示：同時有山麓與山頂時顯示 `山麓/頂 cm`，僅有單一值時顯示單一 `cm`；展開詳情列仍保留「山麓/頂」拆解。
- **積雪欄位語意修正與影像連結常數化**（[#2](https://github.com/paiih/yuzawa-snow/pull/2)）：
  - tenki.jp 單一積雪值改寫入 `snowTopCm`（`snowBaseCm` 固定為 `null`），並清除石打丸山殘留舊值 `0`，使「山麓/頂」顯示與山頂積雪語意一致。
  - 官方即時影像連結移入 `update_snow.py` 的 `LIVE_CAM_URLS` 常數，每次執行統一套用；補上岩原官方 YouTube 直播連結（目前 8/14 場）。
- **修正影像連結、神立開放數與升級 Actions**（[#1](https://github.com/paiih/yuzawa-snow/pull/1)）：
  - 修正苗場即時影像連結（原誤指かぐら），補上神立、中里スノーウッド官方影像頁。
  - 將神立 `coursesOpen`／`liftsOpen` 歸 `null`，避免開幕後因保留舊值而卡在 `0`。
  - 升級 `.github/workflows/update-snow.yml` 的 `actions/checkout` 與 `actions/setup-python` 至 `@v7`（Node.js 24），消除 Node.js 20 棄用警告。
  - 同步 README 排程時間與更新行為說明。

### 2026-12-23
- 排程改為每日 4 次自動抓取（JST `05:17 / 07:17 / 15:17 / 17:17`）。
- 修正負溫度解析問題：正規化 Unicode 減號（`U+2212`）與全形減號為 ASCII `-`。

### 2026-12-20
- 建立越後湯澤 14 雪場積雪情報公開頁（`index.html`、`data.json`）、自動抓取程式（`update_snow.py`）與 GitHub Actions 排程（含 2027-03-31 雪季結束停止更新守衛）。
- 調整深色主題配色、雪山夜景橫幅（依視窗寬度切換構圖）、手機版一卡三列概覽與主表雪場欄 sticky、統一數字與 `cm` 間格及官方最後更新時間顯示。
