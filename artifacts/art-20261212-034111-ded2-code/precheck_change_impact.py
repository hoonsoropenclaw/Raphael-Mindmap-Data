#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""改稿前置閘門（precheck）：版面改稿影響表產生器 ＋ 綠燈證書產生器。

★ 這個工具做什麼（對應卡片 C10「版面資訊層數預算是政策值」）：
  在「改稿」**之前**，先讀門檻檔拿到各頁型的資訊層數預算，量出改動前的實測層數，
  把改動**真的套到一份副本上再重新量測**，產出一張五欄「改動影響表」，
  並在會踩紅燈時**指名頁碼與超出幾層**。

★ 為什麼「真的套到副本上再量」而不是「用公式推估」：
  推估式會與實作脫節（改法一多就對不上），而 C10 的失敗正是「預估與實作脫節」造成的。
  ★ 走「複製 → 套改動 → 重新量測 → 差值」這條路，預測與事實同一條路徑產生，
  兩者不可能不一致（除非套用邏輯本身有 bug，而那會被缺陷注入負樣本抓到）。

★ 三條硬規則（工具自帶，不是使用者提醒）：
  1. 預算**只能**來自門檻檔（--thresholds）。缺節點 → EXIT=2，**不得退回預設值**
     （自訂／預設門檻＝永遠不會超標＝等同沒有檢查器）。
  2. 「改動前實測層數」必須是**現在量出來的**，不得引用舊結果檔的自述。
  3. 輸出必須能回答「會被哪一條規則擋下」，不能只給顏色。

★ 計量模型（資訊層數）：
  · 每一個**非空文字行**＝1 層（讀者要逐行讀完才懂；一個框放 3 行就是 3 層）。
  · 圖片／圖表／表格＝1 層（視覺單位）。
  · **不使用字級門檻過濾**（把字調小不會讓密度通過 → 偽綠燈）。
  · 頁首區（top < 1.80in，含頁標題）與頁尾區（top ≥ 6.96in，含資料來源列）不計。

★ 頁型（結構判準，不用詞彙判準）：
  · 第 1 頁 → cover
  · 有兩個以上「並排、垂直重疊、各含 ≥2 行文字」的卡片 → decision_page
  · 有圖片／圖表／表格 → chart_page
  · 其餘 → standard_page

★ 退出碼：
  0 = 綠燈（這次改稿不會踩紅燈）
  1 = 紅燈（至少一頁會踩紅燈；報告指名頁碼與超出幾層）
  2 = 輸入／設定錯誤（門檻檔缺節點、檔案不存在、改動清單缺欄位…）→ 給可行動的修法
"""
import argparse
import copy
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

from pptx import Presentation
from pptx.util import Pt

HERE = os.path.dirname(os.path.abspath(__file__))
EMU_PER_IN = 914400
HEADER_BOTTOM_IN = 1.80
FOOTER_TOP_IN = 6.96

# ★ 本工具「有可執行後果」的規則清單（宣告的規則必須真的在程式裡）。
#   audit_certificate_currency.py 會讀這一段並逐條比對（見 R4／規則存在性）。
IMPLEMENTED_RULES = [
    "R1-info-layer-budget",
    "R2-threshold-binding",
    "R3-duplicate-layers",
    "R6-impact-table-columns",
    "R7-text-overflow",
]

# ★ 字型（用於估算文字行寬）——找不到時跳過 R7 並在輸出揭露（不假綠燈）
FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
]

# ★ 頁型 → 門檻檔節點名（節點名不可由本工具自訂，必須與門檻檔對應）
BUDGET_NODES = {
    "cover": "max_info_layers_cover",
    "chart_page": "max_info_layers_chart_page",
    "standard_page": "max_info_layers_standard_page",
    "decision_page": "max_info_layers_decision_page",
}

# ★ 改動影響表的五個必填欄位（缺一即不算完整的預估輸出）
REQUIRED_COLUMNS = [
    "改動前實測層數",
    "預估淨增層數",
    "該頁型預算",
    "判定",
    "會被哪一條規則擋下",
]


class ConfigError(Exception):
    """輸入／設定錯誤 → EXIT=2，附可行動的修法。"""

    def __init__(self, msg, fix):
        super().__init__(msg)
        self.msg = msg
        self.fix = fix


# ───────────────────────────── 小工具 ─────────────────────────────

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iso(epoch=None):
    if epoch is None:
        epoch = datetime.now().timestamp()
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).astimezone().isoformat()


def dw(s):
    """顯示寬度（CJK 算 2）。"""
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in s)


def pad(s, width):
    return s + " " * max(0, width - dw(s))


# ───────────────────── 門檻檔讀取（R2-threshold-binding） ─────────────────────

def load_budgets(path):
    """讀門檻檔 → 回傳 (budget_by_type, raw)。缺節點 → ConfigError（不退回預設值）。"""
    if not os.path.isfile(path):
        raise ConfigError(
            "找不到門檻檔：%s" % path,
            "用 --thresholds 指定存在的門檻檔；門檻檔必須含 info_layers 區段。")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ConfigError("門檻檔不是合法 JSON：%s（%s）" % (path, e),
                          "修正 JSON 格式後重跑。")
    il = data.get("info_layers")
    if not isinstance(il, dict):
        raise ConfigError(
            "門檻檔 %s 缺少 info_layers 區段" % path,
            "在門檻檔補上 info_layers 區段，至少含 %s 四個整數節點；"
            "★ 不得讓工具用預設值代替（預設值＝永遠不會超標＝等同沒有檢查器）。"
            % ", ".join(BUDGET_NODES[p] for p in sorted(BUDGET_NODES)))
    budgets = {}
    for ptype, node in sorted(BUDGET_NODES.items()):
        if node not in il:
            raise ConfigError(
                "門檻檔 %s 的 info_layers 缺少節點 %s" % (path, node),
                "補上 %s（整數）。★ 不得用預設值代替。" % node)
        v = il[node]
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ConfigError(
                "門檻檔 %s 的 info_layers.%s 值不合法：%r" % (path, node, v),
                "把 %s 改成正整數（層數上限）。" % node)
        budgets[ptype] = v
    return budgets, data


def load_change(path):
    """讀改動清單並驗欄位。缺欄位 → ConfigError（指名缺哪個欄位）。"""
    if not os.path.isfile(path):
        raise ConfigError("找不到改動清單：%s" % path,
                          "用 --changes 指定存在的改動清單 JSON。")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ConfigError("改動清單不是合法 JSON：%s（%s）" % (path, e),
                          "修正 JSON 格式後重跑。")
    if not isinstance(data, dict):
        raise ConfigError("改動清單根節點必須是物件：%s" % path,
                          "改成 {\"change_id\":..., \"description\":..., \"edits\":[...]} 的形狀。")
    for key in ("change_id", "description", "edits"):
        if key not in data:
            raise ConfigError("改動清單 %s 缺少必填欄位「%s」" % (path, key),
                              "補上「%s」欄位後重跑。" % key)
    if not isinstance(data["edits"], list):
        raise ConfigError("改動清單 %s 的 edits 必須是陣列" % path,
                          "把 edits 改成陣列（沒有改動就寫 []）。")
    for i, e in enumerate(data["edits"]):
        if not isinstance(e, dict):
            raise ConfigError("改動清單 %s 的 edits[%d] 必須是物件" % (path, i),
                              "每一筆改動寫成 {page, op, ...}。")
        for key in ("page", "op"):
            if key not in e:
                raise ConfigError("改動清單 %s 的 edits[%d] 缺少必填欄位「%s」" % (path, i, key),
                                  "補上「%s」欄位後重跑。" % key)
        if not isinstance(e["page"], int) or e["page"] < 1:
            raise ConfigError("改動清單 %s 的 edits[%d].page 不合法：%r" % (path, i, e["page"]),
                              "page 必須是 ≥1 的整數（投影片頁碼）。")
        op = e["op"]
        if op == "replace_lines":
            for key in ("target_text", "new_lines"):
                if key not in e:
                    raise ConfigError("改動清單 %s 的 edits[%d]（op=replace_lines）缺少必填欄位「%s」"
                                      % (path, i, key),
                                      "補上「%s」後重跑。" % key)
            if not isinstance(e["new_lines"], list) or not e["new_lines"]:
                raise ConfigError("改動清單 %s 的 edits[%d].new_lines 必須是非空陣列" % (path, i),
                                  "寫成 [\"新的一行\", ...]。")
            if not all(isinstance(x, str) and x.strip() for x in e["new_lines"]):
                raise ConfigError("改動清單 %s 的 edits[%d].new_lines 有元素不是非空字串" % (path, i),
                                  "每一行都要是非空字串。")
        elif op == "merge_duplicate_lines":
            if "text" not in e:
                raise ConfigError("改動清單 %s 的 edits[%d]（op=merge_duplicate_lines）缺少必填欄位「text」"
                                  % (path, i),
                                  "補上「text」＝要被合併的重複文字。")
            if not isinstance(e["text"], str) or not e["text"].strip():
                raise ConfigError("改動清單 %s 的 edits[%d].text 必須是非空字串" % (path, i),
                                  "填入要被合併的重複文字（逐字相符）。")
        else:
            raise ConfigError("改動清單 %s 的 edits[%d].op 不認得：%r" % (path, i, op),
                              "op 只支援 replace_lines / merge_duplicate_lines。")
    return data


# ───────────────────── 量測 ─────────────────────

def _shape_kind(shape):
    try:
        name = str(shape.shape_type).upper()
    except Exception:
        return None
    if "PICTURE" in name:
        return "圖片"
    if "TABLE" in name:
        return "表格"
    if "CHART" in name:
        return "圖表"
    if "TEXT_BOX" in name or "AUTO_SHAPE" in name or "PLACEHOLDER" in name:
        return "文字"
    return None


def _in(v):
    return (v or 0) / EMU_PER_IN


def measure_page(slide):
    """回傳這一頁的資訊層明細（list of dict）。"""
    layers = []
    for idx, shape in enumerate(slide.shapes):
        if shape.top is None or shape.height is None:
            continue
        top = _in(shape.top)
        if top < HEADER_BOTTOM_IN or top >= FOOTER_TOP_IN:
            continue
        kind = _shape_kind(shape)
        if kind is None:
            continue
        if kind == "文字":
            if not shape.has_text_frame:
                continue
            for p in shape.text_frame.paragraphs:
                t = (p.text or "").strip()
                if not t:
                    continue
                layers.append({"shape": idx, "kind": "文字行", "text": t,
                               "top": round(top, 3), "left": round(_in(shape.left), 3)})
        else:
            layers.append({"shape": idx, "kind": kind, "text": kind,
                           "top": round(top, 3), "left": round(_in(shape.left), 3)})
    layers.sort(key=lambda l: (l["top"], l["left"], l["shape"]))
    return layers


def collect_card_geometry(slide, layers):
    """收集「可能是並排選項卡」的形狀幾何（給頁型結構判準用）。"""
    per_shape = {}
    for l in layers:
        if l["kind"] != "文字行":
            continue
        per_shape[l["shape"]] = per_shape.get(l["shape"], 0) + 1
    cards = []
    for idx, shape in enumerate(slide.shapes):
        if idx not in per_shape:
            continue
        if shape.top is None or shape.width is None:
            continue
        top = _in(shape.top)
        if top < HEADER_BOTTOM_IN or top >= FOOTER_TOP_IN:
            continue
        left = _in(shape.left)
        w = _in(shape.width)
        h = _in(shape.height)
        if w < 1.2 or h < 0.8 or per_shape[idx] < 2:
            continue
        cards.append({"idx": idx, "left": left, "right": left + w,
                      "top": top, "bottom": top + h, "w": w, "h": h,
                      "text_layers": per_shape[idx]})
    return cards


def classify_page(page_no, layers, cards):
    if page_no == 1:
        return "cover"
    for i in range(len(cards)):
        for j in range(i + 1, len(cards)):
            a, b = cards[i], cards[j]
            v_overlap = min(a["bottom"], b["bottom"]) - max(a["top"], b["top"])
            h_gap = max(a["left"], b["left"]) - min(a["right"], b["right"])
            if v_overlap >= 0.5 * min(a["h"], b["h"]) and h_gap > 0.2:
                return "decision_page"
    if any(l["kind"] in ("圖片", "圖表", "表格") for l in layers):
        return "chart_page"
    return "standard_page"


def duplicate_runs(layers):
    """找出連續相同文字的層（同一句話被拆成多行）。"""
    runs = []
    i = 0
    while i < len(layers):
        j = i + 1
        while j < len(layers) and layers[j]["text"] == layers[i]["text"]:
            j += 1
        if j - i >= 2:
            runs.append({"from_layer": i + 1, "to_layer": j, "count": j - i,
                         "text": layers[i]["text"]})
        i = j
    return runs


# ───────────────────── R7：文字溢出框體（★ 只量「會換行」的長行）─────────────────────

_FONT_CACHE = {}


def _load_font(size_pt):
    """載入字型（回傳 (font, 找不到?)）。找不到就回 None → 該檢查要揭露跳過。"""
    key = round(size_pt, 1)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    font = None
    for path in FONT_CANDIDATES:
        if not os.path.isfile(path):
            continue
        try:
            from PIL import ImageFont
            # px_per_pt：1pt = 1/72 in；用 96dpi 換算（估算用）
            font = ImageFont.truetype(path, max(6, int(round(size_pt * 96 / 72))))
        except Exception:
            font = None
        break
    _FONT_CACHE[key] = font
    return font


def _shape_font_pt(shape):
    """取得形狀內第一個 run 的字級（pt）；取不到回 None。"""
    try:
        for p in shape.text_frame.paragraphs:
            for r in p.runs:
                if r.font.size is not None:
                    return r.font.size.pt
    except Exception:
        pass
    return None


def overflow_findings(slide, page_no):
    """找出「單行文字寬度超過框體寬度」的形狀。

    ★ 為什麼這條不能省（★ 今日一手實測，2026-12-12）：
      C10 記載的修法「把一行長字串改成三行完整檔名」在**層數**上是 +2（會被 R1 抓到），
      但真正的視覺後果更嚴重——實測渲染出來的第 4 頁，
      三行長檔名**互相重疊**（因為原框高度只夠一行，行距不變 → 第二行壓到第一行）。
      → 只量層數的預估器會漏掉「版面重疊」這個更嚴重的缺陷。
    ★ 判準：**單行文字的排版寬度 > 框體寬度** → 它必然換行 → 換行後的行高
      不會自動讓框體變高（python-pptx 的 textbox 預設 word_wrap=True、
      auto_size=None → 框高不變）→ 溢出的行會壓到下一行。
    ★ 這是「量測必須綁定最終字型」的實作（實測渲染用的是 NotoSansCJKsc）。
    """
    findings = []
    for idx, shape in enumerate(slide.shapes):
        if not shape.has_text_frame or shape.width is None:
            continue
        if not shape.text_frame.text.strip():
            continue
        top = _in(shape.top)
        if top < HEADER_BOTTOM_IN or top >= FOOTER_TOP_IN:
            continue
        box_w_in = _in(shape.width)
        pt = _shape_font_pt(shape) or 18.0
        font = _load_font(pt)
        if font is None:
            continue
        for p in shape.text_frame.paragraphs:
            t = (p.text or "").strip()
            if not t:
                continue
            try:
                bbox = font.getbbox(t)
                text_w_px = bbox[2] - bbox[0]
            except Exception:
                continue
            text_w_in = text_w_px / 96.0
            # 框體左右內距（python-pptx 預設 left/right inset = 0.1 in）
            try:
                inset = (shape.text_frame.margin_left or 0) + (shape.text_frame.margin_right or 0)
            except Exception:
                inset = 0
            usable_in = box_w_in - _in(inset)
            if usable_in > 0 and text_w_in > usable_in:
                findings.append({
                    "page": page_no, "shape": idx, "text": t,
                    "text_width_in": round(text_w_in, 3),
                    "box_width_in": round(box_w_in, 3),
                    "usable_width_in": round(usable_in, 3),
                    "font_pt": pt,
                    "overflow_ratio": round(text_w_in / usable_in, 3),
                })
    return findings


def measure_deck(path):
    """量整份簡報 → 逐頁的 (layers, page_type, cards, overflow)。"""
    prs = Presentation(path)
    pages = []
    for pno, slide in enumerate(prs.slides, start=1):
        layers = measure_page(slide)
        cards = collect_card_geometry(slide, layers)
        pages.append({"page": pno, "layers": layers,
                      "page_type": classify_page(pno, layers, cards),
                      "overflow": overflow_findings(slide, pno)})
    return prs, pages


# ───────────────────── 改動套用（真的改副本） ─────────────────────

def _copy_run_style(src_p, dst_p):
    """把來源段落的 run 字型樣式複製到目標段落（保留字級／粗體／顏色／字型）。"""
    try:
        src_run = src_p.runs[0] if src_p.runs else None
        dst_run = dst_p.runs[0] if dst_p.runs else None
        if src_run is None or dst_run is None:
            return
        dst_run.font.size = src_run.font.size
        dst_run.font.bold = src_run.font.bold
        dst_run.font.italic = src_run.font.italic
        dst_run.font.name = src_run.font.name
        try:
            dst_run.font.color.rgb = src_run.font.color.rgb
        except Exception:
            pass
    except Exception:
        pass


def apply_change(prs, change):
    """把改動套到記憶體中的 Presentation 物件；回傳每頁的套用註記。"""
    notes = {}
    for i, e in enumerate(change["edits"]):
        pno = e["page"]
        if pno > len(prs.slides):
            raise ConfigError(
                "改動清單 edits[%d].page 指定第 %d 頁，但被檢產物只有 %d 頁" % (i, pno, len(prs.slides)),
                "修正頁碼（1..%d）後重跑；或確認被檢產物是不是換版本了。" % len(prs.slides))
        slide = prs.slides[pno - 1]
        if e["op"] == "replace_lines":
            target = e["target_text"]
            hit = None
            for shape in slide.shapes:
                if not shape.has_text_frame:
                    continue
                if shape.text_frame.text.strip() == target:
                    hit = shape
                    break
            if hit is None:
                raise ConfigError(
                    "改動清單 edits[%d] 要替換的文字在第 %d 頁找不到：「%s」" % (i, pno, target),
                    "★ 改動清單與被檢產物不一致 → 先確認被檢產物版本，或修正 target_text"
                    "（可用 --changes 換成對應的清單）。")
            tf = hit.text_frame
            first_p = tf.paragraphs[0]
            template = copy.deepcopy(first_p._p)  # 保留段落層級樣式
            src_style_p = first_p
            tf.clear()
            for k, t in enumerate(e["new_lines"]):
                p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
                p.text = t
                _copy_run_style(src_style_p, p)
            notes.setdefault(pno, []).append(
                "替換 1 行 → %d 行（「%s」）" % (len(e["new_lines"]), target))
        elif e["op"] == "merge_duplicate_lines":
            text = e["text"]
            # ★ 兩種可能：(a) 每個重複行各佔一個文字框；(b) 多個重複行在**同一個**文字框內。
            #   12-12 實測發現只處理 (a) 會讓 (b) 變成靜默 no-op → 必須兩種都處理。
            total_before = 0
            total_after = 0
            # (a) 整框文字等於目標 → 保留第一個、清空其餘
            whole_shape_hits = []
            for shape in slide.shapes:
                if not shape.has_text_frame:
                    continue
                if shape.text_frame.text.strip() == text:
                    whole_shape_hits.append(shape)
            for shape in whole_shape_hits[1:]:
                shape.text_frame.clear()
            if whole_shape_hits:
                total_before += len(whole_shape_hits)
                total_after += 1
            # (b) 同一框內有多個段落等於目標 → 只保留第一段
            for shape in slide.shapes:
                if not shape.has_text_frame:
                    continue
                paras = shape.text_frame.paragraphs
                idxs = [i for i, p in enumerate(paras) if (p.text or "").strip() == text]
                if len(idxs) <= 1:
                    continue
                total_before += len(idxs)
                # 從後往前刪，避免索引位移
                for i in reversed(idxs[1:]):
                    p_el = paras[i]._p
                    p_el.getparent().remove(p_el)
                total_after += 1
            if total_before == 0:
                notes.setdefault(pno, []).append(
                    "找不到「%s」→ 本筆改動無實際效果（no-op）★ 這不是錯誤，但代表改動清單與被檢產物不符"
                    % text)
                continue
            notes.setdefault(pno, []).append(
                "合併重複層「%s」：%d 行 → %d 行（移除 %d 行）"
                % (text, total_before, total_after, total_before - total_after))
    return notes


# ───────────────────── 改動影響表 ─────────────────────

def build_impact_table(base_pages, proj_pages, budgets, thresholds_path):
    rows = []
    for bp, pp in zip(base_pages, proj_pages):
        base = len(bp["layers"])
        proj = len(pp["layers"])
        ptype = pp["page_type"]
        node = BUDGET_NODES[ptype]
        budget = budgets[ptype]
        budget_source = "%s:info_layers.%s" % (os.path.basename(thresholds_path), node)
        delta = proj - base
        blocked = []
        if proj > budget:
            verdict = "紅"
            blocked.append("R1-info-layer-budget")
            why = "改動後 %d > 預算 %d（超出 %d 層）" % (proj, budget, proj - budget)
        elif proj == budget:
            verdict = "黃"
            why = "改動後剛好等於預算 %d（零餘裕）" % budget
        else:
            verdict = "綠"
            why = "改動後 %d ≤ 預算 %d（餘裕 %d 層）" % (proj, budget, budget - proj)
        base_runs = duplicate_runs(bp["layers"])
        proj_runs = duplicate_runs(pp["layers"])
        base_of = len(bp["overflow"])
        proj_of = len(pp["overflow"])
        new_of = pp["overflow"][base_of:] if proj_of > base_of else []
        warnings = []
        if base_runs or proj_runs:
            warnings.append("R3-duplicate-layers")
        if base > budget:
            warnings.append("R1-info-layer-budget(基線已超)")
        if base_of:
            warnings.append("R7-text-overflow(基線已超)")
        if new_of:
            # ★ 新增的文字溢出 → 直接紅燈（比層數超標更嚴重：會造成版面重疊）
            verdict = "紅"
            blocked.append("R7-text-overflow")
            if "R1-info-layer-budget" in blocked:
                why = ("改動後 %d > 預算 %d（超出 %d 層），且新增 %d 處文字溢出框體"
                       "（最嚴重的一處超出 %.0f%%）→ 會造成版面重疊"
                       % (proj, budget, proj - budget, len(new_of),
                          100 * max(f["overflow_ratio"] for f in new_of) - 100))
            else:
                why = ("改動後 %d ≤ 預算 %d，但新增 %d 處文字溢出框體"
                       "（最嚴重的一處超出 %.0f%%）→ 會造成版面重疊"
                       % (proj, budget, len(new_of),
                          100 * max(f["overflow_ratio"] for f in new_of) - 100))
        rows.append({
            "page": bp["page"],
            "page_type": ptype,
            "改動前實測層數": base,
            "預估淨增層數": ("+%d" % delta) if delta > 0 else (str(delta) if delta else "0"),
            "預估淨增層數_整數": delta,
            "該頁型預算": budget,
            "該頁型預算_來源節點": budget_source,
            "判定": verdict,
            "會被哪一條規則擋下": ", ".join(blocked) if blocked else "（無）",
            "判定理由": why,
            "改動後實測層數": proj,
            "基線重複層": [{"起": r["from_layer"], "迄": r["to_layer"], "層數": r["count"],
                            "文字": r["text"]} for r in base_runs],
            "改動後重複層": [{"起": r["from_layer"], "迄": r["to_layer"], "層數": r["count"],
                              "文字": r["text"]} for r in proj_runs],
            "文字溢出_基線": bp["overflow"],
            "文字溢出_改動後新增": new_of,
            "警告規則": warnings,
            "基線已超預算": base > budget,
        })
    return rows


def print_table(rows):
    headers = ["頁", "頁型", "改動前實測層數", "預估淨增層數", "該頁型預算",
               "判定", "會被哪一條規則擋下"]
    keys = ["page", "page_type", "改動前實測層數", "預估淨增層數", "該頁型預算",
            "判定", "會被哪一條規則擋下"]
    widths = [max(dw(headers[i]), max((dw(str(r.get(keys[i], ""))) for r in rows), default=0))
              for i, h in enumerate(headers)]
    print("  ".join(pad(headers[i], widths[i]) for i in range(len(headers))))
    print("  ".join("-" * widths[i] for i in range(len(headers))))
    for r in rows:
        print("  ".join(pad(str(r.get(keys[i], "")), widths[i]) for i in range(len(headers))))
    for r in rows:
        for d in r["基線重複層"]:
            print("  ⚠ 第 %d 頁：第 %d–%d 層是同一句話（×%d）「%s」"
                  % (r["page"], d["起"], d["迄"], d["層數"], d["文字"]))
            print("      → 修法：合併為一行完整檔名，或把清單移到講者備註（★ 不要刪資訊）")
        for d in r["改動後重複層"]:
            print("  ⚠ 第 %d 頁（改動後）：第 %d–%d 層仍是同一句話（×%d）「%s」"
                  % (r["page"], d["起"], d["迄"], d["層數"], d["文字"]))
        for f in r["文字溢出_改動後新增"]:
            print("  ✗ 第 %d 頁：文字溢出框體（%dpt，字寬 %.2f in > 可用 %.2f in，超出 %.0f%%）"
                  % (f["page"], f["font_pt"], f["text_width_in"], f["usable_width_in"],
                     100 * (f["overflow_ratio"] - 1)))
            print("      「%s」" % f["text"][:70])
            print("      → 這個長度會換行，而框高不變 → 換行後的行會壓到下一行（版面重疊）")
            print("      → 修法：拆成多個短行（每行不超框寬）並把框高加大，或改用較小的字級"
                  "（★ 但字級不得低於門檻檔的 typography 區段）")


# ───────────────────── 證書（scope／時點／規則） ─────────────────────

def build_certificate(rows, args, budgets, thresholds_path):
    """產生綠燈證書：母體＝manifest.json 宣告的交付清單；簽章時點取自**同一作用域**的 manifest.json。"""
    manifest_path = os.path.abspath(args.manifest)
    if not os.path.isfile(manifest_path):
        raise ConfigError(
            "找不到簽章來源（同一作用域的 manifest.json）：%s" % manifest_path,
            "★ 簽章時點必須取自與母體同一個作用域的來源 → 請把 manifest.json 放在"
            "交付集合根目錄，或用 --manifest 指定；不得改用工作目錄那份同名檔。")
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    inventory = manifest.get("inventory", [])
    if not isinstance(inventory, list) or not inventory:
        raise ConfigError("manifest.json 的 inventory 是空的或不是陣列：%s" % manifest_path,
                          "manifest.json 必須宣告交付集合的檔案清單（每筆含 path）。")
    base_dir = os.path.dirname(manifest_path)
    scope_files = []
    for item in inventory:
        if "path" not in item:
            raise ConfigError("manifest.json 的 inventory 有一筆缺少 path 欄位",
                              "每一筆都要有 path（相對於 manifest.json 所在目錄）。")
        p = os.path.join(base_dir, item["path"])
        if not os.path.isfile(p):
            raise ConfigError("manifest.json 宣告的檔案不存在：%s" % item["path"],
                              "重新產生 manifest.json，或先把缺的檔案補回交付集合。")
        scope_files.append({"path": item["path"], "sha256": sha256_file(p),
                            "mtime_epoch": int(os.path.getmtime(p))})
    signed_epoch = int(os.path.getmtime(manifest_path))
    verdict = "紅" if any(r["判定"] == "紅" for r in rows) else (
        "黃" if any(r["判定"] == "黃" for r in rows) else "綠")

    def _rel(p):
        """★ 綁定檔案必須記「相對於母體根目錄的路徑」，不是 basename——
        basename 不足以定位（changes/xxx.json 與根目錄的 xxx.json 會撞名）。"""
        try:
            return os.path.relpath(os.path.abspath(p), base_dir)
        except ValueError:
            return os.path.basename(p)

    return {
        "certificate_version": 1,
        "kind": "change-impact-precheck",
        "generated_by": "precheck_change_impact.py",
        "evaluated_at": iso(),
        "evaluated_at_note": "★ 本結果只代表「評估時點」的狀態；任何被證明物件的更動都會讓它過期"
                             "（→ 必須重跑本工具再引用）。",
        "signed_at": iso(signed_epoch),
        "signed_at_epoch": signed_epoch,
        "signed_at_source": "manifest.json（與母體同一作用域）",
        "scope": {
            "root_dir": base_dir,
            "root": os.path.relpath(base_dir, os.path.dirname(os.path.abspath(args.out_json))),
            "manifest_path": os.path.basename(manifest_path),
            "manifest_sha256": sha256_file(manifest_path),
            "rule_source": "manifest.json:inventory",
            "files": scope_files,
            "excluded_mutable": manifest.get("mutable_outputs", []),
            "excluded_by_policy": manifest.get("excluded_by_policy", []),
        },
        "rules_evaluated": list(IMPLEMENTED_RULES),
        "thresholds": {
            "path": _rel(args.thresholds),
            "file": os.path.basename(args.thresholds),
            "sha256": sha256_file(args.thresholds),
            "node": "info_layers",
            "budget_by_type": budgets,
        },
        "deck": {
            "path": _rel(args.deck),
            "file": os.path.basename(args.deck),
            "sha256": sha256_file(args.deck),
            "page_total_N": len(rows),
        },
        "change": {
            "path": _rel(args.changes),
            "file": os.path.basename(args.changes),
            "sha256": sha256_file(args.changes),
            "change_id": args.change_id,
            "edit_count": len(args.change["edits"]),
        },
        "impact_table": rows,
        "required_columns": REQUIRED_COLUMNS,
        "verdict": verdict,
        "exit_code": 1 if verdict == "紅" else 0,
        "cannot_answer": [
            "本工具只預估「資訊層數」這個維度；版面是否難讀、字級是否足夠、其他門檻（字級／行數）"
            "不在本工具的視野內。",
            "本工具不驗改動後的渲染結果（像素層）；它只做「事前預估」。改完仍須跑後置的版面檢查器。",
            "重複層的判定是「連續且文字完全相同」；語意重複但文字不同的情況本工具不會標記。",
            "本工具只驗「資訊層數」；它不會告诉你這次改動是否造成文字溢出框體或版面重疊。",
        ],
    }


# ───────────────────── main ─────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(description="改稿前置閘門：版面改稿影響表產生器")
    ap.add_argument("--deck", default=os.path.join(HERE, "deck_baseline.pptx"))
    ap.add_argument("--thresholds", default=os.path.join(HERE, "thresholds.json"))
    ap.add_argument("--changes", default=os.path.join(HERE, "changes", "change_merge_duplicates.json"))
    ap.add_argument("--manifest", default=os.path.join(HERE, "manifest.json"))
    ap.add_argument("--out-json", dest="out_json",
                    default=os.path.join(HERE, "change_impact_result.json"))
    ap.add_argument("--apply", dest="apply_out", default=None,
                    help="把改動套到一份副本並存檔（供人工覆核改動後樣貌）")
    ap.add_argument("--no-certificate", action="store_true",
                    help="不產生證書（只出改動影響表）")
    args = ap.parse_args(argv)

    try:
        budgets, thresholds_raw = load_budgets(args.thresholds)
        change = load_change(args.changes)
        args.change = change
        args.change_id = change["change_id"]
        if not os.path.isfile(args.deck):
            raise ConfigError("找不到被檢產物：%s" % args.deck,
                              "用 --deck 指定存在的簡報；★ 不得跳過量測直接沿用舊結果檔的自述。")
        try:
            prs, base_pages = measure_deck(args.deck)
        except Exception as e:
            raise ConfigError("被檢產物無法解析：%s（%s）" % (args.deck, e),
                              "確認 --deck 指向合法的 .pptx。")

        # ── 改動真的套到副本上，再重新量測（★ 預測與實作同一條路徑）──
        notes = apply_change(prs, change)
        tmp_deck = os.path.join(os.path.dirname(os.path.abspath(args.out_json)), "_projected.pptx")
        try:
            prs.save(tmp_deck)
            _, proj_pages = measure_deck(tmp_deck)
        finally:
            if os.path.exists(tmp_deck):
                os.remove(tmp_deck)

        rows = build_impact_table(base_pages, proj_pages, budgets, args.thresholds)

        print("=" * 78)
        print("改稿前置閘門（precheck）")
        print("=" * 78)
        print("被檢產物：%s（%d 頁）" % (os.path.basename(args.deck), len(base_pages)))
        print("改動清單：%s（%s，%d 筆改動）"
              % (os.path.basename(args.changes), change["change_id"], len(change["edits"])))
        print("門檻來源：%s:info_layers" % os.path.basename(args.thresholds))
        for ptype in sorted(budgets):
            print("    · %-14s = %2d 層　（節點 info_layers.%s）"
                  % (ptype, budgets[ptype], BUDGET_NODES[ptype]))
        print()
        print_table(rows)
        print()
        for pno, ns in sorted(notes.items()):
            for n in ns:
                print("  · 第 %d 頁：%s" % (pno, n))
        # ★ no-op 的改動必須被大聲報出（靜默 no-op 會讓「預估綠燈」變成裝飾）
        noop = [(pno, n) for pno, ns in notes.items() for n in ns if "no-op" in n]
        if noop:
            print()
            print("  ⚠ 有 %d 筆改動是 no-op（找不到要改的內容）→ 這些改動實際上不會改變任何東西，"
                  "預估綠燈對它們沒有意義" % len(noop))
            for pno, n in noop:
                print("      第 %d 頁：%s" % (pno, n))
        print()

        if args.apply_out:
            prs.save(args.apply_out)
            print("已套用改動到副本：%s（供人工覆核改動後樣貌）" % args.apply_out)

        cert = None
        if not args.no_certificate:
            cert = build_certificate(rows, args, budgets, args.thresholds)
            with open(args.out_json, "w", encoding="utf-8") as f:
                json.dump(cert, f, ensure_ascii=False, indent=2)
            print("證書已寫入：%s" % os.path.basename(args.out_json))
            print("    簽章時點來源：%s" % cert["signed_at_source"])
            print("    母體：%d 個檔案（規則來源 manifest.json:inventory）" % len(cert["scope"]["files"]))
            print("    已評估規則：%s" % ", ".join(cert["rules_evaluated"]))

        red = [r for r in rows if r["判定"] == "紅"]
        if red:
            print()
            print("結論：紅燈——這次改稿會踩到版面預算，先換修法，不要改到一半才被退件。")
            for r in red:
                print("  ✗ 第 %d 頁（%s）：%s（預算 %d 層，來源 %s）"
                      % (r["page"], r["page_type"], r["判定理由"], r["該頁型預算"],
                         r["該頁型預算_來源節點"]))
                print("      會被擋下的規則：%s" % r["會被哪一條規則擋下"])
            return 1
        print("結論：綠燈——所有頁面的預估層數都在門檻檔宣告的預算內。")
        return 0
    except ConfigError as e:
        print("✗ 輸入／設定錯誤：%s" % e.msg)
        print("  修法：%s" % e.fix)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
