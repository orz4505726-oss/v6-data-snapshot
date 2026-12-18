# V6 籌碼與價量快照

GitHub Actions 定時從 FinMind 抓台股資料、計算指標，寫入 `data/latest.md`（給排程閱讀）與 `data/latest.json`（原始數字），並在 `data/history/` 留下每個交易日一份存檔。不需要任何電腦開機。

## 內容

- 加權指數：收盤、漲跌、成交金額與 20 日均額比、SMA20／60／120、RSI14
- 上市三大法人買賣超（億元）、外資連續天數、5 日累計
- 上市融資餘額與融券餘額、日變化
- 台指期日盤與夜盤：近月 OHLC、成交量、結算價、未平倉
- 期貨法人未平倉：大台、小台、微台的外資／投信／自營多空口數、外資淨額日變化與連續天數、空多口數比
- 台指選擇權成交量 PCR、未平倉 PCR、買賣權未平倉前三大履約價
- 前 10 大權值股：收盤、漲跌、成交量、量比、SMA20／60、RSI14、三大法人買賣超（張）、外資連續天數與 5 日累計、外資持股比、融資日變化

## 設定（一次）

1. 在 GitHub 建立一個 **public** repository（例如 `v6-data-snapshot`），把本資料夾全部內容放進去（含 `.github/workflows/snapshot.yml`）。
2. Repository 的 Settings → Actions → General → Workflow permissions 選 **Read and write permissions**。
3. （選用）Settings → Secrets and variables → Actions 新增 `FINMIND_TOKEN`。沒有 token 也能跑，只是 FinMind 的每小時請求上限較低；每次執行約 50 個請求。
4. Actions 分頁 → V6 data snapshot → Run workflow，手動跑第一次，確認 `data/latest.md` 產生且「未取得」一節為「無」。

## 執行時間（台灣時間）

週一至週五 15:40、16:50、21:50；週二至週六 05:15（夜盤收盤後）。GitHub 的排程可能延遲 5～30 分鐘。

## 調整

- 權值股名單：改 `scripts/snapshot.py` 開頭的 `WATCH`。
- 執行時間：改 `.github/workflows/snapshot.yml` 的 cron（UTC）。

每個區塊都標示自己的資料日期。日期不是最新交易日，代表 FinMind 該資料集尚未更新。
