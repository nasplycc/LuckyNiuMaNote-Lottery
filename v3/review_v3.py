#!/usr/bin/env python3
"""双色球 v3 复盘适配器 — 新写代码。

旧（v2）复盘读 outputs 里的 compound_7x2（7+2 复式）判奖；v3 是 14 注
独立单式，没有 compound_7x2（生成器里该字段明确为 null），旧复盘直接
套用会漏判/误判。本适配器读 v3 正式文件（notes[]），逐注按官方奖级判奖。

用法：
  python3 review_v3.py --draw-reds 2,8,15,16,23,32 --draw-blue 3 \
      [--picks ~/workspace/lottery-ssq-v3/outputs/latest_official.json]
不传 --picks 时默认读 outputs/latest_official.json。
"""
import argparse
import json
from pathlib import Path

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--picks", default=str(ROOT / "outputs" / "latest_official.json"))
    ap.add_argument("--draw-reds", required=True, help="如 2,8,15,16,23,32")
    ap.add_argument("--draw-blue", required=True, type=int)
    args = ap.parse_args()

    data = json.loads(Path(args.picks).read_text(encoding="utf-8"))
    if data.get("generator") != "ssq-v3" or not data.get("official"):
        raise SystemExit("picks file is not an official ssq-v3 output; refusing to review")
    draw_reds = {int(x) for x in args.draw_reds.split(",")}
    total = 0
    lines = []
    for i, note in enumerate(data["notes"], 1):
        rh = len(set(note["reds"]) & draw_reds)
        bh = note["blue"] == args.draw_blue
        name, amt = judge(rh, bh)
        total += amt
        lines.append(f"#{i:02d} reds={note['reds']} blue={note['blue']:02d} "
                     f"hits={rh}+{'1' if bh else '0'} prize={name or '-'} ¥{amt}")
    cost = data.get("cost_yuan", 28)
    print(f"period={data.get('period')} cost=¥{cost} total_prize=¥{total} net=¥{total - cost}")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
