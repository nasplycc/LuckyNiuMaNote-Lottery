#!/usr/bin/env python3
"""双色球 v3 回测 — 新写代码。只读历史 CSV（纯数据），不导入任何旧代码。

投注结构：7+2 复式（7 红 + 2 蓝，展开 14 注，¥28/期），与正式发号一致。

方法：
- 取历史库最后 N 期（config.backtest.periods，默认 500）为测试集，按时间顺序走步。
- v3 生成每期复式时只用：固定蓝球轮转状态、回测期内自建的红球使用计数、
  上一期开奖红球（热门规避的复刻检查，本来就是发号前已知信息）。
  不使用当期/未来开奖信息，无偷看。
- 纯随机基线：20 个不同种子，每种子同结构同口径（随机 7 红 + 随机 2 蓝
  展开 14 注）跑满 500 期。
- 指标全部用每注（展开注）口径。一二等奖用 config 的固定保守口径计入
  返奖（并单独计数）。
输出 backtest_results.json，并打印摘要。
"""
import csv
import json
import random
import statistics
from collections import Counter
from pathlib import Path

import generate_v3 as gen

ROOT = Path(__file__).resolve().parent


def load_draws(cfg):
    path = Path(cfg["history_csv"]).expanduser()
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    draws = []
    for r in rows:
        draws.append({
            "draw_id": r["draw_id"], "draw_date": r["draw_date"],
            "reds": sorted(int(r[f"red_{i}"]) for i in range(1, 7)),
            "blue": int(r["blue_1"]),
        })
    return draws


def judge(rc, bh, cfg):
    fx, fl = cfg["backtest"]["fixed_prizes_yuan"], cfg["backtest"]["floating_prize_fixed_yuan"]
    if rc == 6 and bh: return "first", fl["first"]
    if rc == 6: return "second", fl["second"]
    if rc == 5 and bh: return "third", fx["third"]
    if rc == 5 or (rc == 4 and bh): return "fourth", fx["fourth"]
    if rc == 4 or (rc == 3 and bh): return "fifth", fx["fifth"]
    if bh and rc in (0, 1, 2): return "sixth", fx["sixth"]
    return None, 0


def score_notes(notes, draw, cfg):
    s = {"red_hits_sum": 0, "ge3": 0, "ge4": 0, "blue_hits": 0,
         "any_prize_notes": 0, "prize": 0, "prize_counts": Counter()}
    for note in notes:
        rc = len(set(note["reds"]) & set(draw["reds"]))
        bh = note["blue"] == draw["blue"]
        s["red_hits_sum"] += rc
        s["ge3"] += rc >= 3
        s["ge4"] += rc >= 4
        s["blue_hits"] += bh
        name, amt = judge(rc, bh, cfg)
        if name:
            s["any_prize_notes"] += 1
            s["prize"] += amt
            s["prize_counts"][name] += 1
    return s


def aggregate(per_period, cfg):
    n_periods = len(per_period)
    n_notes = sum(p["n"] for p in per_period)
    tot = {k: sum(p[k] for p in per_period)
           for k in ("red_hits_sum", "ge3", "ge4", "blue_hits", "any_prize_notes", "prize")}
    counts = Counter()
    for p in per_period: counts.update(p["prize_counts"])
    cost = n_notes * cfg["price_yuan_per_note"]
    return {
        "periods": n_periods, "notes": n_notes,
        "avg_red_hits_per_note": tot["red_hits_sum"] / n_notes,
        "pct_ge3_red": 100 * tot["ge3"] / n_notes,
        "pct_ge4_red": 100 * tot["ge4"] / n_notes,
        "blue_hit_rate_pct": 100 * tot["blue_hits"] / n_notes,
        "any_prize_note_rate_pct": 100 * tot["any_prize_notes"] / n_notes,
        "total_cost_yuan": cost, "total_prize_yuan": tot["prize"],
        "return_rate_pct": 100 * tot["prize"] / cost,
        "prize_counts": dict(counts),
    }


def gini(values):
    xs = sorted(values)
    n = len(xs)
    if sum(xs) == 0: return 0.0
    cum = sum((i + 1) * x for i, x in enumerate(xs))
    return (2 * cum) / (n * sum(xs)) - (n + 1) / n


def run_v3(cfg, test_draws, all_draws):
    idx0 = all_draws.index(test_draws[0])
    state = None
    per_period, red_usage = [], Counter()
    blues_by_period = []
    popular_notes = 0
    for j, draw in enumerate(test_draws):
        prev_reds = all_draws[idx0 + j - 1]["reds"] if idx0 + j > 0 else None
        seed = cfg["backtest"]["v3_seed"] + j
        result, state = gen.generate_period(cfg, draw["draw_id"], seed=seed,
                                            state=state, prev_reds=prev_reds)
        notes = result["notes"]
        compound = result["compound_7x2"]
        s = score_notes(notes, draw, cfg); s["n"] = len(notes)
        per_period.append(s)
        red_usage.update(compound["reds"])  # 复式口径：7 红各 +1/期
        blues_by_period.append(set(compound["blues"]))
        for note in notes:
            pop, _ = gen.is_popular(note["reds"], prev_reds)
            popular_notes += pop
    # 蓝球：任一蓝球相邻出现的最大间隔（期）；连续 8 期是否覆盖全部 16 个
    blue_max_gap = {}
    for b in range(1, 17):
        ps = [j for j, bs in enumerate(blues_by_period) if b in bs]
        gaps = [y - x for x, y in zip(ps, ps[1:])]
        blue_max_gap[b] = max(gaps) if gaps else len(test_draws)
    window = cfg["generation"]["blue_rotation"]["coverage_periods"]
    eight_cover = all(
        len(set().union(*blues_by_period[j:j + window])) == 16
        for j in range(len(blues_by_period) - window + 1))
    counts = [red_usage.get(n, 0) for n in range(1, 34)]
    struct = {
        "structure": "7+2 compound",
        "blue_distinct_per_period": 2,
        "blue_any_8_consecutive_periods_cover_all_16": eight_cover,
        "blue_max_gap_periods_per_blue": {str(k): v for k, v in sorted(blue_max_gap.items())},
        "blue_overall_max_gap_periods": max(blue_max_gap.values()),
        "red_usage_basis": "compound appearances (7 reds per period)",
        "red_usage_min": min(counts), "red_usage_max": max(counts),
        "red_usage_max_min_ratio": max(counts) / min(counts),
        "red_usage_gini": round(gini(counts), 4),
        "popular_form_notes": popular_notes,
        "popular_form_rate_pct": 100 * popular_notes / (len(test_draws) * cfg["notes_per_period"]),
    }
    return aggregate(per_period, cfg), struct


def run_random(cfg, test_draws, all_draws, seed):
    """纯随机基线：同为 7+2 结构（随机 7 红 + 随机 2 蓝），只差选号方法。"""
    rng = random.Random(seed)
    idx0 = all_draws.index(test_draws[0])
    per_period, red_usage, popular = [], Counter(), 0
    for j, draw in enumerate(test_draws):
        prev_reds = all_draws[idx0 + j - 1]["reds"] if idx0 + j > 0 else None
        reds7 = sorted(rng.sample(range(1, 34), 7))
        blues2 = sorted(rng.sample(range(1, 17), 2))
        notes = gen.expand_compound(reds7, blues2)
        s = score_notes(notes, draw, cfg); s["n"] = len(notes)
        per_period.append(s)
        red_usage.update(reds7)
        for note in notes:
            pop, _ = gen.is_popular(note["reds"], prev_reds)
            popular += pop
    agg = aggregate(per_period, cfg)
    counts = [red_usage.get(n, 0) for n in range(1, 34)]
    agg["red_usage_max_min_ratio"] = max(counts) / min(counts)
    agg["red_usage_gini"] = round(gini(counts), 4)
    agg["popular_form_rate_pct"] = 100 * popular / (len(test_draws) * cfg["notes_per_period"])
    return agg


def main():
    cfg = gen.load_config()
    draws = load_draws(cfg)
    n = cfg["backtest"]["periods"]
    test = draws[-n:]
    v3, struct = run_v3(cfg, test, draws)
    seeds = [1000 + i for i in range(cfg["backtest"]["random_baseline_seeds"])]
    base = [run_random(cfg, test, draws, s) for s in seeds]
    keys = ["avg_red_hits_per_note", "pct_ge3_red", "pct_ge4_red", "blue_hit_rate_pct",
            "any_prize_note_rate_pct", "return_rate_pct",
            "red_usage_max_min_ratio", "red_usage_gini", "popular_form_rate_pct"]
    baseline = {}
    for k in keys:
        vals = [b[k] for b in base]
        baseline[k] = {"mean": round(statistics.mean(vals), 4),
                       "stdev": round(statistics.stdev(vals), 4) if len(vals) > 1 else 0.0,
                       "min": round(min(vals), 4), "max": round(max(vals), 4)}
    out = {
        "data": {"total_draws_in_history": len(draws),
                 "first": f"{draws[0]['draw_id']} {draws[0]['draw_date']}",
                 "last": f"{draws[-1]['draw_id']} {draws[-1]['draw_date']}",
                 "test_first": f"{test[0]['draw_id']} {test[0]['draw_date']}",
                 "test_last": f"{test[-1]['draw_id']} {test[-1]['draw_date']}",
                 "test_periods": len(test),
                 "notes_per_period": cfg["notes_per_period"],
                 "structure": "7+2 compound expanded to 14 notes per period"},
        "v3": v3, "v3_structure": struct,
        "random_baseline_20_seeds": baseline,
    }
    (ROOT / "backtest_results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
