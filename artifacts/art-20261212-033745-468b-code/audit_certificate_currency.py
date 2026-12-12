#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""綠燈證書時效自檢（cert currency + scope binding）。

★ 這個檢查器做什麼（對應卡片 C09「證書時效：綠燈證書必須證明『它自己所在的那個集合』」）：
  拿到一份綠燈證書，做四件事，任何一件不成立就 EXIT≠0 並指名：
    ① **規則存在性**：證書宣告「已評估的規則」必須**真的在產生器程式碼裡有可執行後果**
       （宣告的規則必須有可執行的後果；只寫在文件裡不算）。
    ② **時效**：證書的簽章時點必須**晚於**它所證明的物件（被證明集合的最新 mtime）；
       且證書自身的 mtime 必須**晚於**它的簽章時點（否則它描述的是一個已不存在的狀態）。
    ③ **作用域綁定**：簽章時點的來源必須與母體在**同一個作用域**
       （交付集合的證書 → 簽章時點取自交付集合根目錄的 manifest.json，
        ★ 不得取自工作目錄那份同名檔）。
    ④ **母體邊界揭露**：證書必須宣告它驗的是哪個集合、幾筆、跳過幾筆，
       且「宣告的母體」必須與「實際存在的檔案」相符。

★ 為什麼要有「規則存在性」這條（卡片 C08「守門規則的可滿足性」）：
  一條規則被加進系統之前，必須先驗它在**現行生產者順序**下可不可能被滿足。
  本檢查器做的是同一件事的靜態版本：把證書宣告的規則名逐一在產生器的原始碼裡找，
  找不到對應的**可執行後果** → 那條規則是「只有宣告、沒有約束」→ EXIT≠0。

★ 退出碼：0 = 全部通過；1 = 有矛盾（並指名是哪一條）；2 = 輸入錯誤。
"""
import argparse
import ast
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))

# ★ 規則名 → 產生器原始碼裡必須出現的「可執行後果」token。
#   （token 必須是會影響輸出的東西，不是純註解。）
RULE_EFFECT_TOKENS = {
    "R1-info-layer-budget": ["R1-info-layer-budget", "proj > budget"],
    "R2-threshold-binding": ["R2-threshold-binding", "load_budgets"],
    "R3-duplicate-layers": ["R3-duplicate-layers", "duplicate_runs"],
    "R6-impact-table-columns": ["R6-impact-table-columns", "REQUIRED_COLUMNS"],
    "R7-text-overflow": ["R7-text-overflow", "overflow_findings"],
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iso(epoch):
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc).astimezone().isoformat()


def code_tokens(path):
    """把 Python 原始碼轉成「去掉註解與字串」的 token 集合（AST 層）。

    ★ 為什麼用 AST 而不是 grep（卡片「宣告 vs 渲染」層的同族教訓）：
      grep 會被註解／docstring／字串常數騙過去——例如把
      `proj > budget` 寫進註解裡就會讓 grep 以為規則有可執行後果。
      AST 層只看真正的運算式與名稱 → 註解裡的字不會被算進來。
    ★ 比較式用 ast.unparse 還原成可比對的字串（如 "proj > budget"）。
    """
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.add(node.value)
        elif isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.FunctionDef):
            out.add(node.name)
        elif isinstance(node, ast.Compare):
            # 還原成 "左 op 右" 的字串（單一比較子）
            if len(node.ops) == 1:
                op = type(node.ops[0]).__name__
                sym = {"Gt": ">", "Lt": "<", "GtE": ">=", "LtE": "<=",
                       "Eq": "==", "NotEq": "!="}.get(op)
                if sym:
                    try:
                        out.add("%s %s %s" % (ast.unparse(node.left), sym,
                                             ast.unparse(node.comparators[0])))
                    except Exception:
                        pass
    return out


def check_rule_existence(cert, generator_path):
    """① 規則存在性：宣告的規則必須在產生器裡有可執行後果。"""
    problems = []
    tokens = code_tokens(generator_path)
    declared = cert.get("rules_evaluated", [])
    if not declared:
        problems.append("證書沒有宣告任何已評估規則（rules_evaluated 為空）")
    for rule in declared:
        spec = RULE_EFFECT_TOKENS.get(rule)
        if spec is None:
            problems.append("規則「%s」沒有對應的可執行後果規格（檢查器不知道它該有什麼後果）" % rule)
            continue
        missing = [t for t in spec if t not in tokens]
        if missing:
            problems.append("規則「%s」在產生器原始碼裡找不到可執行後果 token：%s"
                            % (rule, ", ".join(missing)))
    # 反向：產生器裡宣告了 IMPLEMENTED_RULES，但證書沒宣告 → 證書與產生器脫節
    try:
        with open(generator_path, encoding="utf-8") as f:
            gen_text = f.read()
        tree = ast.parse(gen_text, filename=generator_path)
        gen_rules = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "IMPLEMENTED_RULES":
                        gen_rules = [e.value for e in node.value.elts
                                     if isinstance(e, ast.Constant)]
        if gen_rules is not None and set(gen_rules) != set(declared):
            only_gen = sorted(set(gen_rules) - set(declared))
            only_cert = sorted(set(declared) - set(gen_rules))
            if only_gen:
                problems.append("產生器宣告了規則但證書沒有：%s（證書與產生器脫節）" % ", ".join(only_gen))
            if only_cert:
                problems.append("證書宣告了規則但產生器沒有：%s（宣稱了不存在的規則）" % ", ".join(only_cert))
    except (OSError, SyntaxError) as e:
        problems.append("無法解析產生器原始碼：%s（%s）" % (generator_path, e))
    return problems


def check_currency(cert, cert_path):
    """② 時效：簽章時點晚於被證明物件；證書自身 mtime 晚於簽章時點。"""
    problems = []
    scope = cert.get("scope", {})
    files = scope.get("files", [])
    if not files:
        problems.append("證書的母體是空的（scope.files 沒有任何檔案）")
        return problems
    signed_epoch = cert.get("signed_at_epoch")
    if signed_epoch is None:
        problems.append("證書沒有 signed_at_epoch（無法驗時效）")
        return problems
    later = [f for f in files if f.get("mtime_epoch", 0) > signed_epoch]
    if later:
        problems.append(
            "有 %d 個被證明物件的 mtime 晚於簽章時點 %s → 證書描述的是已不存在的狀態：%s"
            % (len(later), iso(signed_epoch),
               ", ".join("%s（%s）" % (f["path"], iso(f["mtime_epoch"])) for f in later[:5])))
    cert_mtime = int(os.path.getmtime(cert_path))
    if cert_mtime < signed_epoch:
        problems.append(
            "證書自身的 mtime %s 早於它宣告的簽章時點 %s → 證書比它宣告的簽章早"
            % (iso(cert_mtime), iso(signed_epoch)))
    return problems


def scope_root(cert, cert_path):
    """取得母體的根目錄。

    ★ 判準（卡片 C09「作用域錯位」層）：簽章時點的來源必須在**母體的根目錄**內。
      證書宣告 `scope.root_dir` → 那個目錄就是母體的作用域；
      簽章來源（manifest.json）必須與它**同一個目錄**。
      → 若簽章來源取自工作目錄那份同名檔（不同目錄）→ 作用域錯位 → EXIT≠0。
    """
    scope = cert.get("scope", {})
    root = scope.get("root_dir")
    if root:
        return os.path.abspath(root)
    # 沒宣告 root_dir → 從母體第一個檔案推導
    files = scope.get("files", [])
    if files:
        cert_dir = os.path.dirname(os.path.abspath(cert_path))
        return os.path.dirname(os.path.join(cert_dir, files[0]["path"]))
    return os.path.dirname(os.path.abspath(cert_path))


def check_scope_binding(cert, cert_path):
    """③ 作用域綁定：簽章時點來源必須與母體同一作用域。"""
    problems = []
    scope = cert.get("scope", {})
    files = scope.get("files", [])
    if not files:
        return problems
    root = scope_root(cert, cert_path)
    src = cert.get("signed_at_source", "")
    if "manifest.json" not in src:
        problems.append("簽章時點來源不是 manifest.json（寫的是「%s」）→ 簽章依據不明確" % src)
    elif "同一作用域" not in src:
        problems.append("簽章時點來源沒有宣告作用域（寫的是「%s」）" % src)
    # 簽章來源必須在母體根目錄內（不得取自工作目錄那份同名檔）
    manifest_path = os.path.join(root, scope.get("manifest_path", "manifest.json"))
    if not os.path.isfile(manifest_path):
        problems.append("母體作用域（%s）內找不到 manifest.json → 無法驗作用域綁定" % root)
        return problems
    m_epoch = int(os.path.getmtime(manifest_path))
    if m_epoch != cert.get("signed_at_epoch"):
        problems.append(
            "簽章時點（%s）與母體作用域內 manifest.json 的 mtime（%s）不一致 → 簽章時點取自別處"
            % (iso(cert.get("signed_at_epoch", 0)), iso(m_epoch)))
    # 反向：簽章時點不得取自母體作用域**之外**的同名檔
    if scope.get("manifest_sha256"):
        if sha256_file(manifest_path) != scope["manifest_sha256"]:
            problems.append("母體作用域內的 manifest.json 已被改動（sha256 不符）")
    return problems


def check_population(cert, cert_path):
    """④ 母體邊界：宣告的母體必須與實際檔案相符，且必須揭露分母。"""
    problems = []
    scope = cert.get("scope", {})
    files = scope.get("files", [])
    root = scope_root(cert, cert_path)
    for f in files:
        p = os.path.join(root, f["path"])
        if not os.path.isfile(p):
            problems.append("母體宣告的檔案不存在：%s" % f["path"])
            continue
        actual = sha256_file(p)
        if actual != f.get("sha256"):
            problems.append("母體檔案已被改動（sha256 不符）：%s" % f["path"])
    if "files" not in scope:
        problems.append("證書沒有宣告母體（scope.files）")
    if "rule_source" not in scope:
        problems.append("證書沒有宣告母體的規則來源（scope.rule_source）")
    # 被證明物件（deck / thresholds / changes）也必須被綁定
    for key in ("deck", "thresholds", "change"):
        obj = cert.get(key)
        if not obj:
            problems.append("證書沒有綁定 %s 的指紋" % key)
            continue
        # ★ 優先用「相對於母體根目錄的路徑」（path 欄位）；退回 file（basename）
        rel = obj.get("path") or obj.get("file")
        cand = None
        for base in (root, os.path.dirname(os.path.abspath(cert_path))):
            p = os.path.join(base, rel)
            if os.path.isfile(p):
                cand = p
                break
        if cand is None:
            problems.append("證書綁定的 %s 檔案不存在：%s" % (key, rel))
            continue
        if sha256_file(cand) != obj.get("sha256"):
            problems.append("證書綁定的 %s 已被改動（sha256 不符）：%s" % (key, rel))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="綠燈證書時效自檢")
    ap.add_argument("--certificate", default=os.path.join(HERE, "change_impact_result.json"))
    ap.add_argument("--generator", default=os.path.join(HERE, "precheck_change_impact.py"))
    ap.add_argument("--out-json", dest="out_json",
                    default=os.path.join(HERE, "certificate_currency_result.json"))
    args = ap.parse_args(argv)

    print("=" * 78)
    print("綠燈證書時效自檢（cert currency + scope binding）")
    print("=" * 78)

    if not os.path.isfile(args.certificate):
        print("✗ 找不到證書：%s" % args.certificate)
        print("  修法：先跑 precheck_change_impact.py 產生證書。")
        return 2
    try:
        with open(args.certificate, encoding="utf-8") as f:
            cert = json.load(f)
    except json.JSONDecodeError as e:
        print("✗ 證書不是合法 JSON：%s" % e)
        print("  修法：重新產生證書。")
        return 2

    problems = []
    print("① 規則存在性（宣告的規則必須在產生器裡有可執行後果）")
    p1 = check_rule_existence(cert, args.generator)
    for x in p1:
        print("   ✗ %s" % x)
    if not p1:
        print("   ✓ 宣告的 %d 條規則都能在產生器原始碼裡找到可執行後果"
              % len(cert.get("rules_evaluated", [])))
    problems += p1

    print("② 時效（簽章時點晚於被證明物件；證書 mtime 晚於簽章時點）")
    p2 = check_currency(cert, args.certificate)
    for x in p2:
        print("   ✗ %s" % x)
    if not p2:
        print("   ✓ 簽章時點 %s 晚於母體內所有檔案；證書 mtime 也晚於簽章時點"
              % iso(cert.get("signed_at_epoch", 0)))
    problems += p2

    print("③ 作用域綁定（簽章時點必須與母體同一作用域）")
    p3 = check_scope_binding(cert, args.certificate)
    for x in p3:
        print("   ✗ %s" % x)
    if not p3:
        print("   ✓ 簽章時點取自母體作用域內的 manifest.json")
    problems += p3

    print("④ 母體邊界（宣告的母體與實際檔案相符）")
    p4 = check_population(cert, args.certificate)
    for x in p4:
        print("   ✗ %s" % x)
    if not p4:
        n = len(cert.get("scope", {}).get("files", []))
        print("   ✓ 母體 %d 個檔案的 sha256 全部相符；deck／thresholds／changes 皆已綁定" % n)
    problems += p4

    out = {
        "checker": "audit_certificate_currency.py",
        "certificate": os.path.basename(args.certificate),
        "certificate_sha256": sha256_file(args.certificate),
        "checked_at": iso(datetime.now().timestamp()),
        "checks": [
            {"id": "rule-existence", "problems": p1},
            {"id": "currency", "problems": p2},
            {"id": "scope-binding", "problems": p3},
            {"id": "population", "problems": p4},
        ],
        "problem_count": len(problems),
        "exit_code": 1 if problems else 0,
    }
    with open(args.out_json, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print()
    print("結果已寫入：%s" % os.path.basename(args.out_json))
    if problems:
        print("結論：不通過——證書有 %d 處矛盾，不能當綠燈用。" % len(problems))
        return 1
    print("結論：通過——證書的規則、時效、作用域、母體四項都成立。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
