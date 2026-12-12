#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交付閘門：把三向結果跑一遍，全部通過才 EXIT=0。

★ 三向結果（這是本產出最重要的驗收結構）：
  ① 良品（merge 修法）→ EXIT=0
  ② 缺陷注入版（把某頁灌到超預算）→ EXIT=1 且**指名第 N 頁與超出幾層**
  ③ 空改動清單 → EXIT=0
  ＋ 缺節點負樣本 → EXIT=2 並指名缺什麼
  ＋ 雙向反向探針：門檻改小 → 必須報紅；門檻還原 → 必須回綠

★ 為什麼要「雙向」反向探針（卡片 C10 kp7）：
  只做單向（改小會紅）不足以證明它是門檻驅動的——
  ★ 「還原後回綠」才是「它真的在讀門檻檔、而不是剛好會紅」的證據。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PRECHECK = os.path.join(HERE, "precheck_change_impact.py")
AUDIT = os.path.join(HERE, "audit_certificate_currency.py")

CASES = [
    # (名稱, 期望退出碼, 額外參數)
    ("良品：合併重複層修法", 0, ["--changes", os.path.join(HERE, "changes", "change_merge_duplicates.json")]),
    ("缺陷注入：把一行拆成三行（灌到超預算）", 1,
     ["--changes", os.path.join(HERE, "changes", "change_break_long_filename.json")]),
    ("空改動清單", 0, ["--changes", os.path.join(HERE, "changes", "change_empty.json")]),
    ("負樣本：門檻檔缺 info_layers 區段", 2,
     ["--thresholds", os.path.join(HERE, "changes", "thresholds_missing_section.json")]),
]


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE)
    return p.returncode, p.stdout, p.stderr


def main():
    print("=" * 78)
    print("交付閘門：三向結果 ＋ 雙向反向探針")
    print("=" * 78)
    results = []
    tmpdir = tempfile.mkdtemp(prefix="precheck-verify-")
    try:
        # ── 三向結果 ──
        for name, expect, extra in CASES:
            out_json = os.path.join(tmpdir, "result_%d.json" % len(results))
            rc, so, se = run([sys.executable, PRECHECK, "--out-json", out_json] + extra)
            ok = (rc == expect)
            print("[%s] %s" % ("PASS" if ok else "FAIL", name))
            print("      期望 EXIT=%d，實際 EXIT=%d" % (expect, rc))
            if not ok:
                print("      --- stdout ---")
                print("      " + so.replace("\n", "\n      ")[:2500])
                if se.strip():
                    print("      --- stderr ---")
                    print("      " + se.replace("\n", "\n      ")[:1500])
            results.append({"case": name, "expected_exit": expect, "actual_exit": rc,
                            "pass": ok, "stdout_tail": so[-1500:]})

        # ── 反向探針：缺陷版必須指名頁碼與超出幾層 ──
        print()
        red = next((r for r in results if r["expected_exit"] == 1), None)
        if red:
            names_ok = ("第 4 頁" in red["stdout_tail"]) and ("超出 1 層" in red["stdout_tail"])
            rule_ok = "R1-info-layer-budget" in red["stdout_tail"]
            # ★ R7：紅燈輸出必須同時指出「文字溢出框體」（版面重疊）——
            #   這是只有量層數的預估器會漏掉的缺陷（今日一手實測：渲染出來的三行長檔名互相重疊）。
            r7_ok = "R7-text-overflow" in red["stdout_tail"] and "文字溢出框體" in red["stdout_tail"]
            print("[%s] 紅燈輸出必須指名頁碼與超出幾層" % ("PASS" if names_ok else "FAIL"))
            if not names_ok:
                print("      輸出：\n      " + red["stdout_tail"][-1200:])
            print("[%s] 紅燈輸出必須指名會被哪一條規則擋下" % ("PASS" if rule_ok else "FAIL"))
            print("[%s] 紅燈輸出必須同時指出文字溢出框體（版面重疊）" % ("PASS" if r7_ok else "FAIL"))
            if not r7_ok:
                print("      輸出：\n      " + red["stdout_tail"][-1200:])
            results.append({"case": "紅燈指名頁碼與超出層數", "pass": names_ok})
            results.append({"case": "紅燈指名規則", "pass": rule_ok})
            results.append({"case": "紅燈指名文字溢出（R7）", "pass": r7_ok})

        # ── 反向探針：門檻改小 → 報紅；還原 → 回綠 ──
        print()
        th = os.path.join(HERE, "thresholds.json")
        backup = os.path.join(tmpdir, "thresholds.json.bak")
        shutil.copy2(th, backup)
        try:
            with open(th, encoding="utf-8") as f:
                orig = json.load(f)
            tight = json.loads(json.dumps(orig))
            tight["info_layers"]["max_info_layers_decision_page"] = 5
            with open(th, "w", encoding="utf-8") as f:
                json.dump(tight, f, ensure_ascii=False, indent=2)
            rc1, so1, _ = run([sys.executable, PRECHECK,
                               "--changes", os.path.join(HERE, "changes", "change_merge_duplicates.json"),
                               "--out-json", os.path.join(tmpdir, "tight.json")])
            print("[%s] 反向探針 A：門檻改小（decision 13→5）必須報紅（實際 EXIT=%d）"
                  % ("PASS" if rc1 == 1 else "FAIL", rc1))
            results.append({"case": "反向探針A：門檻改小→報紅", "expected_exit": 1,
                            "actual_exit": rc1, "pass": rc1 == 1})
        finally:
            shutil.copy2(backup, th)
        rc2, so2, _ = run([sys.executable, PRECHECK,
                           "--changes", os.path.join(HERE, "changes", "change_merge_duplicates.json"),
                           "--out-json", os.path.join(tmpdir, "restored.json")])
        print("[%s] 反向探針 B：門檻還原必須回綠（實際 EXIT=%d）" % ("PASS" if rc2 == 0 else "FAIL", rc2))
        results.append({"case": "反向探針B：門檻還原→回綠", "expected_exit": 0,
                        "actual_exit": rc2, "pass": rc2 == 0})

        # ── 回歸：同一文字框內的多個重複行也要能被合併（12-12 實測發現的缺陷）──
        print()
        same_box = os.path.join(tmpdir, "same_box.pptx")
        try:
            from pptx import Presentation
            from pptx.util import Inches, Pt
            prs = Presentation()
            prs.slide_width = Inches(10)
            prs.slide_height = Inches(7.5)
            sl = prs.slides.add_slide(prs.slide_layouts[6])
            box = sl.shapes.add_textbox(Inches(0.9), Inches(2.0), Inches(8.2), Inches(2.0))
            tf = box.text_frame
            for i, t in enumerate(["前置說明", "隨件對照表（附件清單）",
                                   "隨件對照表（附件清單）", "隨件對照表（附件清單）",
                                   "後置說明"]):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.text = t
                for r in p.runs:
                    r.font.size = Pt(14)
            prs.save(same_box)
            ch = {"change_id": "REG-SAMEBOX", "description": "回歸測試",
                  "edits": [{"page": 1, "op": "merge_duplicate_lines",
                             "text": "隨件對照表（附件清單）"}]}
            cpath = os.path.join(tmpdir, "same_box_change.json")
            with open(cpath, "w", encoding="utf-8") as f:
                json.dump(ch, f, ensure_ascii=False)
            rc7, so7, _ = run([sys.executable, PRECHECK, "--deck", same_box,
                               "--changes", cpath, "--no-certificate"])
            merged_ok = ("3 行 → 1 行" in so7) and ("no-op" not in so7)
            print("[%s] 回歸：同一文字框內的重複行也必須被合併（不得靜默 no-op）"
                  % ("PASS" if merged_ok else "FAIL"))
            if not merged_ok:
                print("      " + so7[-1200:])
            results.append({"case": "回歸：同框內重複行合併", "expected_exit": 0,
                            "actual_exit": rc7, "pass": merged_ok})
        except Exception as e:
            print("[FAIL] 回歸測試（同框內重複行）建置失敗：%s" % e)
            results.append({"case": "回歸：同框內重複行合併", "pass": False})

        # ── 證書時效自檢（對良品證書）──
        print()
        cert_json = os.path.join(tmpdir, "good.json")
        rc3, so3, _ = run([sys.executable, PRECHECK,
                           "--changes", os.path.join(HERE, "changes", "change_merge_duplicates.json"),
                           "--out-json", cert_json])
        rc4, so4, se4 = run([sys.executable, AUDIT, "--certificate", cert_json,
                             "--out-json", os.path.join(tmpdir, "cur.json")])
        print("[%s] 綠燈證書的時效自檢必須 EXIT=0（實際 EXIT=%d）"
              % ("PASS" if rc4 == 0 else "FAIL", rc4))
        if rc4 != 0:
            print("      " + (so4 or se4)[:2000])
        results.append({"case": "證書時效自檢（良品）", "expected_exit": 0,
                        "actual_exit": rc4, "pass": rc4 == 0})

        # ── 證書時效自檢的負樣本：簽章時點早於母體 → 必須 EXIT=1 ──
        with open(cert_json, encoding="utf-8") as f:
            cert = json.load(f)
        stale = json.loads(json.dumps(cert))
        stale["signed_at_epoch"] = 1
        stale["signed_at"] = "1970-01-01T00:00:00+00:00"
        stale_path = os.path.join(tmpdir, "stale.json")
        with open(stale_path, "w", encoding="utf-8") as f:
            json.dump(stale, f, ensure_ascii=False, indent=2)
        rc5, so5, se5 = run([sys.executable, AUDIT, "--certificate", stale_path,
                             "--out-json", os.path.join(tmpdir, "cur2.json")])
        print("[%s] 負樣本：簽章時點早於母體必須 EXIT=1（實際 EXIT=%d）"
              % ("PASS" if rc5 == 1 else "FAIL", rc5))
        if rc5 != 1:
            print("      " + (so5 or se5)[:2000])
        results.append({"case": "證書時效負樣本：過期證書", "expected_exit": 1,
                        "actual_exit": rc5, "pass": rc5 == 1})

        # ── 證書時效自檢的負樣本：宣稱不存在的規則 ──
        fake = json.loads(json.dumps(cert))
        fake["rules_evaluated"] = ["R99-rule-that-does-not-exist"]
        fake_path = os.path.join(tmpdir, "fake.json")
        with open(fake_path, "w", encoding="utf-8") as f:
            json.dump(fake, f, ensure_ascii=False, indent=2)
        rc6, so6, se6 = run([sys.executable, AUDIT, "--certificate", fake_path,
                             "--out-json", os.path.join(tmpdir, "cur3.json")])
        print("[%s] 負樣本：宣稱不存在的規則必須 EXIT=1（實際 EXIT=%d）"
              % ("PASS" if rc6 == 1 else "FAIL", rc6))
        if rc6 != 1:
            print("      " + (so6 or se6)[:2000])
        results.append({"case": "證書時效負樣本：幽靈規則", "expected_exit": 1,
                        "actual_exit": rc6, "pass": rc6 == 1})
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    failed = [r for r in results if not r.get("pass")]
    print()
    print("=" * 78)
    print("總計：%d 項，%d 通過，%d 失敗" % (len(results), len(results) - len(failed), len(failed)))
    if failed:
        for f in failed:
            print("  ✗ %s" % f["case"])
        print("結論：不通過——交付閘門紅燈，不得登記為作品。")
        return 1
    print("結論：通過——三向結果、雙向反向探針、證書時效與其兩支負樣本全部成立。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
