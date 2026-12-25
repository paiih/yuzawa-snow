# 越後湯澤積雪情報

越後湯澤周邊 14 個雪場的積雪情報公開頁：狀態、山麓/山頂積雪、24 小時降雪、開放雪道、未來 3 日/7 日預測降雪、官方即時影像連結。
公開頁：https://paiih.github.io/yuzawa-snow/

- `index.html`：版面，讀取 `data.json` 渲染。
- `data.json`：雪況快照數據。
- `update_snow.py`：抓取程式（Python 標準函式庫，無額外依賴）。
- `.github/workflows/update-snow.yml`：GitHub Actions 排程，每日日本時間 05:17 / 07:17 / 15:17 / 17:17 自動抓取（GitHub 排程可能延遲數小時），每次成功抓取會更新 `asOfJst` 並 commit（2027-04-01 後停止寫檔）。也可在 repo 的 Actions 分頁手動 Run workflow。
- 自動更新只到 **2027-03-31**（日本時間）全天為止：2027 年 3 月底雪季結束，`update_snow.py` 在 2027-04-01 00:00 JST 之後直接結束、不抓數據、不寫 `data.json`。workflow 排程之後仍會觸發但無變更可 commit（空跑）；要完全停用可到 repo 的 Actions 分頁選「Update snow data」→「···」→ Disable workflow。

## 資料來源

- [tenki.jp](https://tenki.jp/season/ski/category/4/18/)（日本気象協会）各雪場頁：狀態、積雪（tenki.jp 僅提供單一積雪值，對應山頂／最大積雪，寫入 `snowTopCm`；`snowBaseCm` 固定為 `null`）、過去 24 小時降雪、今日高低溫、未來 3 日/7 日預測降雪合計、纜車/雪道總數；岩原未來 7 日預測表同出自 tenki.jp。
- [湯澤町役場積雪情報](https://www.town.yuzawa.lg.jp/kurashinojoho/kurashi_tetsuzuki/3/3/3359.html)：積雪、今日降雪、本季最高、氣溫、天氣、觀測時間。
- 中里スノーウッド在 tenki.jp 無對應雪場頁，保留既有值不自動更新。
- 抓取或解析失敗的欄位保留舊值，不清成 null；全部來源失敗時不 commit。
- 未公布欄位以 null 表示，頁面顯示 —。影像欄只放各雪場官方 live camera 連結（定義於 `update_snow.py` 的 `LIVE_CAM_URLS`，每次執行自動套用），查不到官方連結的雪場為 null。
