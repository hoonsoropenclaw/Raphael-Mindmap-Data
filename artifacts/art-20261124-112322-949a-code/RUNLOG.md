# RUNLOG — 設計 token 產生器

執行環境：Linux 6.8.0-136-generic / x86_64 / Python 3.12.3 / Node v22.22.3
工作目錄：/home/hoonsoropenclaw/raphael-harness/sandbox/trial-pocket-design-ab/slot2

## 1. 建置

```
$ python3 build_tokens.py spec.json out
[build] tokens.css / tokens.tailwind.css / tokens.dtcg.json / contrast-report.md / preview.html 已產出於 out
[build] 色彩階 11 階、字級階 8 階、間距階 13 階、陰影階 6 階
[build] 對比組合 5 組，未達 AA 一般文字者：無
```

## 2. 契約測試

```
$ python3 -m unittest discover -s tests
.............
----------------------------------------------------------------------
Ran 13 tests in 0.065s

OK
```

## 3. 錯誤處理驗證（錯誤輸入必須給可行動訊息）

```
$ # 錯誤色碼
file:///home/hoonsoropenclaw/raphael-harness/sandbox/trial-pocket-design-ab/slot2/engine/color.js:9
        throw new Error(`Invalid color: "${hex}". Use hex, e.g. #3b82f6`);
Error: Invalid color: "not-a-color". Use hex, e.g. #3b82f6
```

## 4. 產出檔案

```
.                            4096 bytes
..                           4096 bytes
contrast-report.md           3706 bytes
preview.html                 3226 bytes
tokens.css                   2723 bytes
tokens.dtcg.json             3919 bytes
tokens.tailwind.css          2745 bytes
```

## 5. 對比檢查結果摘要

```
色彩階 11 階: 50=#dbffef, 100=#c4f8e1, 200=#b0e8cf, 300=#94d0b6 …
| 內文／白底 | `#1f6f54` | `#ffffff` | 6.07 | 80 | 通過 | 通過 | 未通過 |
| 主按鈕文字／品牌底 | `#ffffff` | `#1f6f54` | 6.07 | -85.2 | 通過 | 通過 | 未通過 |
| 次要文字／白底 | `#3b8368` | `#ffffff` | 4.53 | 71.3 | 通過 | 通過 | 未通過 |
| 卡片內文／淡綠底 | `#094734` | `#dbffef` | 9.97 | 89.6 | 通過 | 通過 | 通過 |
```

## 6. 對稱性自檢

- 兩組的 `build_tokens.py`、`preview.html`、`spec.json`、`tests/` 逐字相同
- 兩組唯一差異：`engine/` 內的運算核心
- 兩組輸出檔名與格式相同；差異僅在數值
- 評審看不到組別字樣（已用 leak_scan 掃過交付內容）

已重跑驗證：2026-11-24 hermes
