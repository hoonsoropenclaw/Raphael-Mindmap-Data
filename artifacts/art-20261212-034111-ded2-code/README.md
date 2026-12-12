# 改稿前置閘門：版面改稿影響表產生器 ＋ 綠燈證書時效自檢

**一句話**：在改稿**之前**，先讀門檻檔拿到版面預算，量出改動前的實測層數，
把改動**真的套到一份副本上再重新量測**，產出一張五欄「改動影響表」，
回答「這次改稿會不會踩紅燈、會被哪一條規則擋下、該怎麼修」。

**環境**：N100 Linux／Python 3.12／python-pptx 1.0.2／Pillow（無需網路、無需金鑰）。

---

## 1. 為什麼需要它

卡片 `dev-ui-design--版面資訊層數預算是政策值` 記載的真實失敗鏈條（2026-12-02 一手實測）：

```
12-01 為修 page 5 的「檔名斷行」，把一行長字串改成三行附件清單
  → 資訊層數 12 → 14（資訊量不變，只是被拆成三行）
  → 超過 decision_page 預算 13
  → audit_info_layers.py 紅
  → 整條 build 死在第 [8/13] 步
  → 交付鏈整段沒跑 → 使用者拿到的是舊版
```

★ 這個副作用**在改稿前是可以機械預估的**（改動淨增層數 × 該頁預算），但當時沒有做。
本產出就是那個「事前預估閘門」。

★ 更關鍵的是：第 11／12／13 層**全部是同一句話**「隨件對照表（附件清單）」。
只報「14 > 13」是不夠的——修法只能靠人肉比對。
本工具會直接報「連續 N 層是同一句話」，並指出修法是**合併**（不是刪資訊）。

---

## 2. 快速開始

```bash
cd delivery

# 產生母版（簡報 + 圖表）
python3 make_fixture.py

# 產生交付集合的 manifest（★ 同一作用域的簽章時點來源）
python3 build_manifest.py

# ── 良品：合併重複層修法（預期 EXIT=0）──
python3 precheck_change_impact.py \
    --changes changes/change_merge_duplicates.json

# ── 缺陷注入：把一行拆成三行（預期 EXIT=1，並指名第 4 頁、超出 2 層）──
python3 precheck_change_impact.py \
    --changes changes/change_break_long_filename.json

# ── 空改動清單（預期 EXIT=0）──
python3 precheck_change_impact.py \
    --changes changes/change_empty.json

# ── 綠燈證書時效自檢（對產出的證書）──
python3 audit_certificate_currency.py

# ── 交付閘門：三向結果 + 雙向反向探針 + 證書負樣本 ──
python3 check_all.py
```

---

## 3. 參數與環境變數

| 參數 | 預設 | 用途 |
|---|---|---|
| `--deck` | `deck_baseline.pptx` | 被檢產物（簡報） |
| `--thresholds` | `thresholds.json` | **門檻檔**（預算的唯一來源） |
| `--changes` | `changes/change_safe.json` | 改動清單 JSON |
| `--manifest` | `manifest.json` | 簽章時點來源（★ 必須與母體同一作用域） |
| `--out-json` | `change_impact_result.json` | 證書輸出路徑 |
| `--apply` | （無） | 把改動套到副本並存檔（供人工覆核改動後樣貌） |
| `--no-certificate` | 關 | 只出改動影響表，不產證書 |

★ **無環境變數、無金鑰、無網路**。

---

## 4. 輸出格式（改動影響表的五個必填欄位）

| 欄位 | 意義 |
|---|---|
| 改動前實測層數 | ★ 現在量出來的，不是引用舊結果檔的自述 |
| 預估淨增層數 | 改動後實測 − 改動前實測 |
| 該頁型預算 | 值來自門檻檔，**並附來源節點**（`thresholds.json:info_layers.max_info_layers_decision_page`） |
| 判定 | 綠／黃／紅 |
| 會被哪一條規則擋下 | 例：`R1-info-layer-budget`；綠燈時為「（無）」 |

★ 第 5 欄最關鍵：**沒有它，預估器只給一個顏色，讀者還得自己回頭查是哪條規則。**

---

## 5. 規則清單（宣告的規則必須有可執行後果）

| 規則 | 內容 | 可執行後果 |
|---|---|---|
| `R1-info-layer-budget` | 改動後層數 ≤ 該頁型預算 | 超標 → EXIT=1 並指名頁碼與超出層數 |
| `R2-threshold-binding` | 預算只能來自門檻檔 | 缺節點 → EXIT=2，**不退回預設值** |
| `R3-duplicate-layers` | 連續相同文字＝重複層 | 報「第 N–M 層是同一句話」＋ 修法建議 |
| `R6-impact-table-columns` | 影響表五欄必填 | 五欄缺一 → 輸出規格不合規 |
| `R7-text-overflow` | 單行文字寬度 ≤ 框體可用寬度 | 溢出 → EXIT=1 並指名超出幾％＋ 修法 |

★ `audit_certificate_currency.py` 會用 **AST 層**（不是 grep 文字比對）
驗這五條規則在產生器原始碼裡**真的有可執行後果**；宣稱一條不存在的規則 → EXIT=1。

### 5.1 ★ 為什麼要有 R7（今日一手實測，2026-12-12）

C10 記載的修法「把一行長字串改成三行完整檔名」在**層數**上是 +2（會被 R1 抓到），
但真正的視覺後果**更嚴重**：實測渲染出來的第 4 頁，
三行長檔名**互相重疊**（原框高度只夠一行，換行後行距不變 → 第二行壓到第一行）。

→ ★ **只量層數的預估器會漏掉「版面重疊」這個更嚴重的缺陷。**
→ R7 用「單行文字的排版寬度 > 框體可用寬度」作判準（量測綁定最終字型 NotoSansCJK）。
→ 這是本產出在實作過程中**新發現**的規則層，不是既有卡片的既有規則。

---

## 6. 計量模型（資訊層數）

- **每一個非空文字行＝1 層**（讀者要逐行讀完才懂；一個框放 3 行就是 3 層）。
- 圖片／圖表／表格＝1 層。
- **不使用字級門檻過濾** → 把字調小不會讓密度通過（避免偽綠燈）。
- 頁首區（top < 1.80 in，含頁標題）與頁尾區（top ≥ 6.96 in，含資料來源列）不計。
- 頁型：**結構判準**（並排卡片 → decision_page；有圖 → chart_page；第 1 頁 → cover），
  不用「頁面含請示二字」這種詞彙判準。

---

## 7. 退出碼

| 碼 | 意義 |
|---|---|
| 0 | 綠燈：這次改稿不會踩紅燈 |
| 1 | 紅燈：至少一頁會踩紅燈（指名頁碼與超出層數） |
| 2 | 輸入／設定錯誤（門檻檔缺節點、檔案不存在、改動清單缺欄位…）→ 附可行動的修法 |

---

## 8. 已知邊界（本工具不能回答什麼）

- 只預估「資訊層數」這個維度；版面是否難讀、字級是否足夠、其他門檻不在視野內。
- **不驗改動後的渲染結果（像素層）**；它只做「事前預估」。改完仍須跑後置的版面檢查器。
- 重複層的判定是「連續且文字完全相同」；語意重複但文字不同的情況不會被標記。
- 套用改動時會重建受影響文字框的段落，**格式不保留**（供量測與人工覆核用，不是正式改稿產物）。
- 門檻檔的政策值目前仍是「每專案一份」；全庫 13 份門檻檔的政策值相同 →
  真正的解法是政策值有單一來源（見卡片 kp9），本產出未處理這一層。

---

## 9. 檔案清單

```
delivery/
├── precheck_change_impact.py      # 主工具：改稿影響表產生器 + 證書產生
├── audit_certificate_currency.py  # 綠燈證書時效自檢（規則存在性/時效/作用域/母體）
├── check_all.py                   # 交付閘門：三向結果 + 雙向反向探針 + 證書負樣本
├── make_fixture.py                # 產生母版（deck_baseline.pptx + chart_baseline.png）
├── build_manifest.py              # 產生 manifest.json（母體清單 + 簽章時點來源）
├── thresholds.json                # 門檻檔（預算的唯一來源）
├── deck_baseline.pptx             # 被檢母版（5 頁）
├── chart_baseline.png             # 母版的圖表
├── changes/
│   ├── change_break_long_filename.json   # 缺陷注入：把一行拆成三行 → 紅燈
│   ├── change_merge_duplicates.json      # 良品：合併重複層 → 綠燈
│   ├── change_empty.json                 # 空改動清單 → 綠燈
│   └── thresholds_missing_section.json   # 負樣本：門檻檔缺 info_layers 區段 → EXIT=2
├── manifest.json                  # 交付集合母體清單 ＋ 簽章時點來源
├── change_impact_result.json      # 證書（執行後產生）
├── certificate_currency_result.json # 證書自檢結果（執行後產生）
└── RUNLOG.md                      # 執行紀錄
```
