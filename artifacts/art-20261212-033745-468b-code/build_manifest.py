#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""產生交付集合的 manifest.json（★ 同一作用域的簽章時點來源）。

★ 為什麼簽章時點必須取自這個檔案（卡片 C09「作用域錯位」層）：
  證書的母體是「交付集合」；簽章時點如果取自工作目錄那份同名 manifest.json，
  就是**母體在交付集合、參考時點在工作目錄** → 兩個作用域 → 證明的是集合外的同名物。
  → 所以 manifest.json 必須放在**交付集合根目錄**，且被檢工具與證書都在同一目錄下。

★ 這個檔案同時是「母體的規則來源」（inventory 清單）——
  證書宣告「我驗的是哪幾個檔案」的依據就是這份清單，不是白名單。
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# ★ 交付集合的檔案清單（★ 母體就是這份清單；不在清單裡的檔案不在母體內）
INVENTORY = [
    "precheck_change_impact.py",
    "audit_certificate_currency.py",
    "make_fixture.py",
    "build_manifest.py",
    "thresholds.json",
    "deck_baseline.pptx",
    "chart_baseline.png",
    "changes/change_break_long_filename.json",
    "changes/change_merge_duplicates.json",
    "changes/change_empty.json",
    "changes/thresholds_missing_section.json",
    "check_all.py",
    "README.md",
]

# ★ 可變產物（每次跑都會變）→ 明確排除在母體之外，並宣告排除理由
MUTABLE_OUTPUTS = [
    "change_impact_result.json",
    "certificate_currency_result.json",
    "check_all_result.json",
    "RUNLOG.md",
    "_projected.pptx",
    "deck_after_change.pptx",
]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    out = os.path.join(HERE, "manifest.json")
    items = []
    missing = []
    for rel in INVENTORY:
        p = os.path.join(HERE, rel)
        if not os.path.isfile(p):
            missing.append(rel)
            continue
        items.append({"path": rel, "sha256": sha256_file(p),
                      "size": os.path.getsize(p)})
    if missing:
        print("✗ 交付集合缺檔：%s" % ", ".join(missing))
        print("  修法：先把缺的檔案產出來，再重跑 build_manifest.py。")
        return 1
    data = {
        "manifest_version": 1,
        "purpose": "交付集合的母體清單 ＋ 同一作用域的簽章時點來源",
        "scope_note": "★ 證書的母體＝本檔 inventory；簽章時點＝本檔的 mtime"
                      "（與母體同一作用域，不得改用工作目錄那份同名檔）。",
        "inventory": items,
        "inventory_count": len(items),
        "mutable_outputs": MUTABLE_OUTPUTS,
        "excluded_by_policy": [
            {"path": "__pycache__/", "reason": "Python 執行期快取，非交付物"},
            {"path": "_projected.pptx", "reason": "預估器的中間產物（每次重跑內容可能不同）"},
        ],
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("manifest 已寫入：%s（母體 %d 個檔案）" % (out, len(items)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
