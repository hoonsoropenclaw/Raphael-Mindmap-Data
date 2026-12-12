#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""產生測試用的行政簡報母版（deck_baseline.pptx）與圖表 PNG。

★ 這份母版是為了讓 precheck_change_impact.py 有真實的量測對象，
  並且**重現 C10 卡片記載的真實失敗鏈條**（2026-12-02 一手實測）：
    第 5 頁（decision_page）基線 12 層 → 預算 13
    → 12-01 為修「檔名斷行」把一行長字串改成三行附件清單 → 12 → 14 層
    → 超過 13 → audit_info_layers.py 紅 → 整條 build 死在 [8/13] → 使用者拿到舊版。
  → ★ 修法是**合併**（14 → 10）或**改寫法**，**不是刪資訊**。

★ 本檔是**建置端**（不屬於交付集合的執行路徑），但放在交付集合內，
  讓「交付集合自足」驗收時可以重現母版。
"""
import os

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

HERE = os.path.dirname(os.path.abspath(__file__))

INK = RGBColor(0x1A, 0x1A, 0x1A)
ACCENT = RGBColor(0x1F, 0x4E, 0x79)
MUTED = RGBColor(0x55, 0x55, 0x55)
LIGHT = RGBColor(0xE8, 0xEE, 0xF4)


def _textbox(slide, left, top, width, height, lines, size=16, bold=False, color=INK):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ln
        for r in p.runs:
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.color.rgb = color
            r.font.name = "Noto Sans CJK TC"
    return box


def _card(slide, left, top, width, height, title, lines, fill=LIGHT):
    sh = slide.shapes.add_shape(1, Inches(left), Inches(top), Inches(width), Inches(height))
    sh.fill.solid()
    sh.fill.fore_color.rgb = fill
    sh.line.color.rgb = ACCENT
    sh.line.width = Pt(1)
    tf = sh.text_frame
    tf.word_wrap = True
    all_lines = [title] + list(lines)
    for i, ln in enumerate(all_lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ln
        for r in p.runs:
            r.font.size = Pt(15 if i == 0 else 13)
            r.font.bold = (i == 0)
            r.font.color.rgb = ACCENT if i == 0 else INK
            r.font.name = "Noto Sans CJK TC"
    return sh


def _make_chart_png(path):
    W, H = 900, 460
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W - 1, H - 1], outline=(210, 210, 210), width=2)
    data = [("第1季", 0.62), ("第2季", 0.71), ("第3季", 0.68), ("第4季", 0.83)]
    base_y, max_h = 400, 320
    bw, gap = 120, 70
    x0 = 110
    for i, (lab, v) in enumerate(data):
        h = int(max_h * v)
        x = x0 + i * (bw + gap)
        d.rectangle([x, base_y - h, x + bw, base_y], fill=(31, 78, 121))
        d.text((x + bw // 2 - 12, base_y - h - 26), "%.0f%%" % (v * 100), fill=(26, 26, 26))
        d.text((x + bw // 2 - 20, base_y + 10), lab, fill=(85, 85, 85))
    d.line([60, base_y, W - 40, base_y], fill=(120, 120, 120), width=2)
    img.save(path)


def build(out_deck, out_png):
    _make_chart_png(out_png)
    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ── 第 1 頁：封面（cover）──
    s = prs.slides.add_slide(blank)
    _textbox(s, 0.7, 0.55, 8.6, 0.9, ["113 學年度校園午餐食品安全查核成果"], size=30, bold=True, color=ACCENT)
    _textbox(s, 0.7, 1.15, 8.6, 0.5, ["暨 114 學年度改善方案（示範母版）"], size=18, color=MUTED)
    _textbox(s, 0.7, 2.30, 8.6, 0.5, ["報告單位：食品安全查核專案小組"], size=14, color=MUTED)
    _textbox(s, 0.7, 6.98, 8.6, 0.4, ["資料來源：本專案小組查核結果彙整"], size=10, color=MUTED)

    # ── 第 2 頁：現況（standard_page）──
    s = prs.slides.add_slide(blank)
    _textbox(s, 0.7, 0.55, 8.6, 0.8, ["一、現況：整體不合格率 23.8%"], size=26, bold=True, color=ACCENT)
    _textbox(s, 0.9, 2.00, 8.2, 0.5, ["查核完成率 87.0%（應查核 42 件次、已完成 37 件次）"], size=15)
    _textbox(s, 0.9, 2.60, 8.2, 0.5, ["不合格件次 10 件次，占已查核件次 27.0%"], size=15)
    _textbox(s, 0.9, 3.20, 8.2, 0.5, ["最弱面向：廚房清潔與病媒防制（不合格率 40.0%）"], size=15)
    _textbox(s, 0.9, 3.80, 8.2, 0.5, ["次弱面向：廚房等候時間（不合格率 33.3%）"], size=15)
    _textbox(s, 0.9, 4.40, 8.2, 0.5, ["問卷回收 181 份（回收率 91.0%）"], size=15)
    _textbox(s, 0.7, 6.98, 8.6, 0.4, ["資料來源：本專案小組查核結果彙整；問卷為受測廚房人員自填"], size=10, color=MUTED)

    # ── 第 3 頁：方案比較（decision_page，兩個並排選項卡）──
    s = prs.slides.add_slide(blank)
    _textbox(s, 0.7, 0.55, 8.6, 0.8, ["二、改善方案比較"], size=26, bold=True, color=ACCENT)
    _card(s, 0.7, 2.00, 4.2, 2.30, "方案甲（全面稽查）",
          ["增聘外查人力 2 名", "每月稽查 1 次", "經費 186,000 元", "預期不合格率降至 12%"])
    _card(s, 5.2, 2.00, 4.2, 2.30, "方案乙（重點稽查）",
          ["針對最弱兩面向", "每季稽查 1 次", "經費 94,000 元", "預期不合格率降至 18%"])
    _textbox(s, 0.9, 4.70, 8.2, 0.5, ["兩案差額 92,000 元，對應第三方查核與溫度監測之增聘"], size=15)
    _textbox(s, 0.7, 6.98, 8.6, 0.4, ["資料來源：本專案小組試算"], size=10, color=MUTED)

    # ── 第 4 頁：★ 重現 C10 真實失敗鏈條的那一頁（decision_page，基線 **12 層**）──
    #   C10 記載的 14 層構成：第 11／12／13 層全部是同一句話「隨件對照表（附件清單）」，
    #   病根是 12-01 為修「檔名斷行」把一行長字串改成三行附件清單 → 12 → 14 層。
    #   ★ 本母版做成「改稿前」狀態：12 層（≤ 預算 13），
    #     其中第 10／11／12 層是同一句話（重複層偵測要能抓到），
    #     而 break 改動（把那行換成三行完整檔名）→ 14 層 → 紅燈。
    s = prs.slides.add_slide(blank)
    _textbox(s, 0.7, 0.55, 8.6, 0.8, ["三、請示事項"], size=26, bold=True, color=ACCENT)
    _card(s, 0.7, 2.00, 4.2, 2.00, "方案甲（建議採行）",
          ["增聘外查人力 2 名", "每月稽查 1 次", "經費 186,000 元"])
    _card(s, 5.2, 2.00, 4.2, 2.00, "方案乙（備案）",
          ["針對最弱兩面向", "每季稽查 1 次", "預期不合格率降至 18%"])
    _textbox(s, 0.9, 4.20, 8.2, 0.45, ["差額 92,000 元換取第三方查核與溫度監測"], size=15)
    # ★ 三行完全相同的附件清單（＝C10 記載的第 10／11／12 層）
    _textbox(s, 0.9, 4.75, 8.2, 0.40, ["隨件對照表（附件清單）"], size=14)
    _textbox(s, 0.9, 5.20, 8.2, 0.40, ["隨件對照表（附件清單）"], size=14)
    _textbox(s, 0.9, 5.65, 8.2, 0.40, ["隨件對照表（附件清單）"], size=14)
    _textbox(s, 0.7, 6.98, 8.6, 0.4, ["資料來源：本專案小組試算"], size=10, color=MUTED)

    # ── 第 5 頁：查核結果（chart_page）──
    s = prs.slides.add_slide(blank)
    _textbox(s, 0.7, 0.55, 8.6, 0.8, ["四、各季不合格率趨勢"], size=26, bold=True, color=ACCENT)
    s.shapes.add_picture(out_png, Inches(0.9), Inches(2.00), Inches(8.2), Inches(4.19))
    _textbox(s, 0.9, 6.35, 8.2, 0.45, ["第 4 季不合格率 17%，較第 1 季下降 15 個百分點"], size=15)
    _textbox(s, 0.7, 6.98, 8.6, 0.4, ["資料來源：本專案小組查核結果彙整"], size=10, color=MUTED)

    prs.save(out_deck)
    return out_deck


if __name__ == "__main__":
    d = os.path.join(HERE, "deck_baseline.pptx")
    p = os.path.join(HERE, "chart_baseline.png")
    build(d, p)
    print("deck  →", d)
    print("chart →", p)
