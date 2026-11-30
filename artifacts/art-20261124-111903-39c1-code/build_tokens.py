#!/usr/bin/env python3
"""設計 token 產生器 CLI（baseline 與 candidate 共用同一份實作）。

唯一可變的是 engine/：
  - baseline  ：engine/palette_engine_baseline.py + engine/engine_baseline_cli.py
  - candidate ：engine/gen.mjs + vendored 外部設計 token 函式庫（color.js / tokens.js）

CLI 介面、輸出檔名、輸出格式、報告格式、測試全部逐字相同。
A/B 的自變因只有「運算核心」一項。

用法：
  python3 build_tokens.py <spec.json> <out_dir>
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_engine(spec_path: Path) -> dict:
    """呼叫 engine 取回運算結果。argv 由 engine/cmd.json 指定。"""
    cmd = json.loads((HERE / "engine" / "cmd.json").read_text(encoding="utf-8"))["argv"]
    proc = subprocess.run(cmd + [str(spec_path)], cwd=str(HERE),
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"engine 執行失敗（exit={proc.returncode}）\n"
                         f"--- stderr ---\n{proc.stderr[-3000:]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"engine 輸出不是合法 JSON：{exc}\n"
                         f"--- stdout 前 500 字 ---\n{proc.stdout[:500]}")


def write_tokens(out: Path, data: dict) -> None:
    (out / "tokens.css").write_text(data["exports"]["css"], encoding="utf-8")
    (out / "tokens.tailwind.css").write_text(data["exports"]["tailwind"], encoding="utf-8")
    (out / "tokens.dtcg.json").write_text(data["exports"]["dtcg"], encoding="utf-8")


def write_contrast_report(out: Path, data: dict, spec: dict) -> None:
    p = data["pairs"]
    lines = [
        "# 對比檢查報告（WCAG 2.1 + APCA 0.0.98G-4g）",
        "",
        "## 1. 前景／背景對比",
        "",
        "| 組合 | 前景 | 背景 | WCAG 對比 | APCA Lc | AA 一般文字 | AA 大文字 | AAA 一般文字 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in p:
        lines.append(
            f"| {row['label']} | `{row['fg']}` | `{row['bg']}` | {row['contrast']} | "
            f"{row['apca']} | {'通過' if row['aa_normal'] else '未通過'} | "
            f"{'通過' if row['aa_large'] else '未通過'} | "
            f"{'通過' if row['aaa_normal'] else '未通過'} |")
    lines += [
        "",
        "判定規則：WCAG 2.1 AA 一般文字 ≥ 4.5、AA 大文字 ≥ 3.0、AAA 一般文字 ≥ 7.0；"
        "APCA 用來補足 WCAG 在深色底與細字級的落差（|Lc| < 15 視為不可讀、< 30 需查）。",
        "",
        "## 2. 色彩階",
        "",
        "| 階 | 色碼 |",
        "|---|---|",
    ]
    for step, hexv in data["palette"].items():
        lines.append(f"| {step} | `{hexv}` |")
    lines += ["", "## 3. 字級階（流體）", "",
              "| 階 | 最小 px | 最大 px | clamp() | line-height | letter-spacing |",
              "|---|---|---|---|---|---|"]
    for t in data["type"]:
        lines.append(f"| {t['name']} | {t['min_px']} | {t['max_px']} | `{t['clamp']}` | "
                     f"{t['line_height']} | `{t['letter_spacing']}` |")
    lines += ["", "## 4. 間距階", "", "| 名稱 | px | rem |", "|---|---|---|"]
    for s in data["spacing"]:
        lines.append(f"| {s['name']} | {s['px']} | `{s['rem']}` |")
    lines += ["", "## 5. 陰影階", "", "| 級 | CSS |", "|---|---|"]
    for sh in data["shadows"]:
        lines.append(f"| {sh['name']} | `{sh['css']}` |")
    lines += ["",
              "## 6. 字體", "",
              f"- sans：`{spec['fonts']['sans']}`",
              f"- mono：`{spec['fonts']['mono']}`",
              "",
              "## 7. 未通過項目",
              ""]
    fails = [r for r in p if not r["aa_normal"]]
    if fails:
        for r in fails:
            lines.append(f"- **{r['label']}**：WCAG 對比 {r['contrast']} 未達一般文字 4.5"
                         f"（前景 `{r['fg']}` / 背景 `{r['bg']}`，APCA Lc {r['apca']}）")
    else:
        lines.append("- 無：所有組合皆達 WCAG AA 一般文字門檻。")
    lines.append("")
    (out / "contrast-report.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    spec_path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "spec.json"
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "out"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)

    data = run_engine(spec_path)
    write_tokens(out_dir, data)
    write_contrast_report(out_dir, data, spec)
    (out_dir / "preview.html").write_text(
        (HERE / "preview.html").read_text(encoding="utf-8"), encoding="utf-8")

    fails = [r["label"] for r in data["pairs"] if not r["aa_normal"]]
    print(f"[build] tokens.css / tokens.tailwind.css / tokens.dtcg.json / "
          f"contrast-report.md / preview.html 已產出於 {out_dir}")
    print(f"[build] 色彩階 {len(data['palette'])} 階、字級階 {len(data['type'])} 階、"
          f"間距階 {len(data['spacing'])} 階、陰影階 {len(data['shadows'])} 階")
    print(f"[build] 對比組合 {len(data['pairs'])} 組，未達 AA 一般文字者：{fails or '無'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
