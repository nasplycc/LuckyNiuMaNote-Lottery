#!/usr/bin/env python3
"""双色球 v3 复盘适配器 — 新写代码。

v3 主推是 7+2 复式。本适配器优先按 picks 里的 compound_7x2 判奖：
把 7 红 + 2 蓝展开为 14 注（C(7,6) x 2），逐注按官方奖级判级汇总。
若 picks 同时带 notes[]，校验其与复式展开严格一致（不一致时以复式
展开为准并打印警告）；只有 notes[] 的旧文件才退回逐注判奖。

用法：
  python3 review_v3.py --draw-reds 2,8,15,16,23,32 --draw-blue 3 \
      [--picks ~/workspace/lottery-ssq-v3/outputs/latest_official.json]
  python3 review_v3.py --self-test
不传 --picks 时默认读 outputs/latest_official.json。
"""
import argparse
import json
from collections import Counter
from pathlib import Path

import generate_v3 as gen

ROOT = Path(__file__).resolve().parent

FIXED = {"third": 3000, "fourth": 200, "fifth": 10, "sixth": 5}
FLOATING_FIXED = {"first": 5_000_000, "second": 100_000}  # 保守固定口径，仅作估算


def judge(red_hits, blue_hit):
    if red_hits == 6 and blue_hit:
        return "一等奖", FLOATING_FIXED["first"]
    if red_hits == 6:
        return "二等奖", FLOATING_FIXED["second"]
    if red_hits == 5 and blue_hit:
        return "三等奖", FIXED["third"]
    if red_hits == 5 or (red_hits == 4 and blue_hit):
        return "四等奖", FIXED["fourth"]
    if red_hits == 4 or (red_hits == 3 and blue_hit):
        return "五等奖", FIXED["fifth"]
    if blue_hit and red_hits in (0, 1, 2):
        return "六等奖", FIXED["sixth"]
    return None, 0


def notes_from_picks(data):
    """优先 compound_7x2 展开；notes[] 仅作一致性校验/旧文件兜底。
    返回 (notes, source_label, warning_or_None)。"""
    compound = data.get("compound_7x2")
    if compound:
        expanded = gen.expand_compound(compound["reds"], compound["blues"])
        warning = None
        if data.get("notes"):
            key = lambda n: (tuple(n["reds"]), n["blue"])
            if Counter(map(key, data["notes"])) != Counter(map(key, expanded)):
                warning = ("WARNING: notes[] 与 compound_7x2 展开不一致，"
                           "已按 compound_7x2 展开判奖")
        return expanded, "compound_7x2", warning
    if data.get("notes"):
        return data["notes"], "notes[] (no compound_7x2)", None
    raise SystemExit("picks file has neither compound_7x2 nor notes[]; refusing to review")


def review(data, draw_reds, draw_blue):
    notes, source, warning = notes_from_picks(data)
    total = 0
    counts = Counter()
    lines = []
    for i, note in enumerate(notes, 1):
        rh = len(set(note["reds"]) & set(draw_reds))
        bh = note["blue"] == draw_blue
        name, amt = judge(rh, bh)
        total += amt
        if name:
            counts[name] += 1
        lines.append(f"#{i:02d} reds={note['reds']} blue={note['blue']:02d} "
                     f"hits={rh}+{'1' if bh else '0'} prize={name or '-'} ¥{amt}")
    return {"notes": notes, "source": source, "warning": warning,
            "total": total, "counts": dict(counts), "lines": lines}


def self_test():
    """构造已知开奖验证判奖总额。
    复式红 1-7、蓝 1,2；开奖红 1-6、蓝 1。展开 14 注：
      蓝1：6红+蓝 一等 x1 (¥5,000,000)；5红+蓝 三等 x6 (¥3,000)
      蓝2：6红 二等 x1 (¥100,000)；5红 四等 x6 (¥200)
    总额应为 5,000,000 + 18,000 + 100,000 + 1,200 = ¥5,119,200。"""
    data = {"generator": "ssq-v3", "official": True, "period": "selftest",
            "cost_yuan": 28,
            "compound_7x2": {"reds": [1, 2, 3, 4, 5, 6, 7], "blues": [1, 2], "cost": 28}}
    data["notes"] = gen.expand_compound(data["compound_7x2"]["reds"],
                                        data["compound_7x2"]["blues"])
    r = review(data, [1, 2, 3, 4, 5, 6], 1)
    expected_total = 5_119_200
    expected_counts = {"一等奖": 1, "三等奖": 6, "二等奖": 1, "四等奖": 6}
    assert len(r["notes"]) == 14, len(r["notes"])
    assert r["total"] == expected_total, (r["total"], expected_total)
    assert r["counts"] == expected_counts, r["counts"]
    # notes[] 被篡改时应报警且仍按复式展开判奖
    bad = json.loads(json.dumps(data))
    bad["notes"][0]["blue"] = 9
    r2 = review(bad, [1, 2, 3, 4, 5, 6], 1)
    assert r2["warning"] and r2["total"] == expected_total
    print(f"self-test OK: 14 notes, total=¥{r['total']}, counts={r['counts']}, "
          f"tampered-notes warning OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--picks", default=str(ROOT / "outputs" / "latest_official.json"))
    ap.add_argument("--draw-reds", help="如 2,8,15,16,23,32")
    ap.add_argument("--draw-blue", type=int)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        self_test()
        return
    if not args.draw_reds or args.draw_blue is None:
        raise SystemExit("--draw-reds and --draw-blue are required (or use --self-test)")

    data = json.loads(Path(args.picks).read_text(encoding="utf-8"))
    if data.get("generator") != "ssq-v3" or not data.get("official"):
        raise SystemExit("picks file is not an official ssq-v3 output; refusing to review")
    draw_reds = [int(x) for x in args.draw_reds.split(",")]
    r = review(data, draw_reds, args.draw_blue)
    cost = data.get("cost_yuan", 28)
    print(f"period={data.get('period')} source={r['source']} notes={len(r['notes'])} "
          f"cost=¥{cost} total_prize=¥{r['total']} net=¥{r['total'] - cost}")
    if r["warning"]:
        print(r["warning"])
    print(f"prize_counts={r['counts']}")
    print("\n".join(r["lines"]))


if __name__ == "__main__":
    main()
