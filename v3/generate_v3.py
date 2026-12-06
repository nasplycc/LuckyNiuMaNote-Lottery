#!/usr/bin/env python3
"""双色球选号 v3 — 新写代码（不依赖、不导入任何 v2/迁移代码）。

投注结构（用户确认，不可变）：主推 = 7+2 复式。
  7 个红球 + 2 个蓝球，展开 C(7,6) x 2 = 14 注，成本 ¥28/期。

选号原则（v3 只改选号方法，不改投注结构）：
- 纯随机打底：7 个红球从全 33 号均匀随机抽取，不用冷热/遗漏/走势
  加权，没有 Top15 之类的候选池截断。
- 跨期均衡：候选 7 红集合按 state 里的 red_usage 打分，累计用得少的
  优先（在多个随机候选中取用量成本最低者，随机性保留）。
- 热门规避：作用在 7 红集合的每个展开 6 红组合上——任一展开注命中
  config 的 4 类热门形态（生日低位集中 / >=4 连号 / 等差 / 复刻上期
  开奖红球）即拒绝该候选。另：7 红集合完整包含上期 6 红时，其展开
  必含复刻注，也会被拒绝。不改变中奖概率，只降分奖概率。
- 蓝球按期轮转：每期取轮转序中的 2 个蓝球，offset 每期 +2，
  连续 8 期覆盖全部 16 个蓝球；任一蓝球每 8 期出现一次。
- 只有带 --official 的正式期次才推进 state.json；状态按期号记录，
  不按输出文件个数计数。演示/试跑不污染状态。
"""
import argparse
import csv
import itertools
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"


def load_config():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def rotation_order(cfg):
    seed = cfg["generation"]["blue_rotation"]["rotation_order_seed"]
    rng = random.Random(seed)
    order = list(range(1, 17))
    rng.shuffle(order)
    return order


def is_popular(reds, prev_reds=None):
    """6 红热门形态过滤（与 config.json 的 popularity_avoidance 一一对应）。"""
    reds = sorted(reds)
    # 1) 纯生日低位集中：6 红全 <=31 且至少 5 个 <=22
    if all(n <= 31 for n in reds) and sum(1 for n in reds if n <= 22) >= 5:
        return True, "birthday_low_concentrated"
    # 2) 长连号：存在 >=4 的连续段
    run = 1
    for a, b in zip(reds, reds[1:]):
        run = run + 1 if b == a + 1 else 1
        if run >= 4:
            return True, "long_consecutive_run"
    # 3) 等差：整体等差，或任意 5 个构成等差（差 1..5）
    diffs = {b - a for a, b in zip(reds, reds[1:])}
    if len(diffs) == 1:
        return True, "arithmetic_progression"
    for combo in itertools.combinations(reds, 5):
        d = {b - a for a, b in zip(combo, combo[1:])}
        if len(d) == 1 and 1 <= next(iter(d)) <= 5:
            return True, "arithmetic_progression_5"
    # 4) 完整复刻上期红球
    if prev_reds is not None and reds == sorted(prev_reds):
        return True, "exact_previous_draw"
    return False, ""


def expand_compound(reds7, blues2):
    """7+2 复式展开为 14 注单式：每个蓝球 x 每个 6 红组合。"""
    notes = []
    for combo in itertools.combinations(sorted(reds7), 6):
        for blue in blues2:
            notes.append({"reds": list(combo), "blue": blue})
    return notes


def compound_is_popular(reds7, prev_reds=None):
    """7 红集合的热门检查：任一展开注热门，或 7 红完整包含上期 6 红
    （展开必含复刻注），即判定该候选热门。"""
    if prev_reds is not None and set(prev_reds) <= set(reds7):
        return True, "contains_exact_previous_draw"
    for combo in itertools.combinations(sorted(reds7), 6):
        pop, reason = is_popular(list(combo), prev_reds)
        if pop:
            return True, reason
    return False, ""


def load_history_rows(cfg):
    path = Path(cfg["history_csv"]).expanduser()
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_prev_reds(cfg, rows=None):
    rows = rows if rows is not None else load_history_rows(cfg)
    if not rows:
        return None
    last = rows[-1]
    return sorted(int(last[f"red_{i}"]) for i in range(1, 7))


def next_period_label(cfg, rows=None):
    """由历史库最后一期推下一期期号（纯数据推导；跨年时福彩会重置年份前缀，
    若与官方期号不符，定时任务可用 --period 显式传入覆盖）。"""
    rows = rows if rows is not None else load_history_rows(cfg)
    if not rows:
        return "unknown-next"
    last_id = str(rows[-1]["draw_id"]).strip()
    try:
        return str(int(last_id) + 1).zfill(len(last_id))
    except ValueError:
        return "unknown-next"


def empty_state():
    return {"rotation_offset": 0, "red_usage": {}, "periods": []}


def generate_period(cfg, period_label, seed=None, state=None, prev_reds=None):
    """生成一期 7+2 复式（¥28）。返回 (result, new_state)，result 含
    compound_7x2 与展开的 notes（14 注）。本函数不写文件；调用方决定
    是否以 official 身份保存状态。
    state.red_usage 口径：每期入选的 7 个红球各 +1（按复式红球组计数，
    不按展开注重复计数）。
    """
    rng = random.Random(seed)
    state = state or {"rotation_offset": 0, "red_usage": {}, "periods": []}
    offset = int(state.get("rotation_offset", 0))
    usage = {int(k): int(v) for k, v in state.get("red_usage", {}).items()}

    # 蓝球：轮转序中从 offset 起取 2 个，每期推进 2，8 期覆盖 16 个
    order = rotation_order(cfg)
    blues = sorted(order[(offset + i) % 16] for i in range(2))
    new_offset = (offset + 2) % 16

    # 红球：多个全 33 号均匀随机候选 7 红集合中，拒绝热门者，
    # 取跨期用量成本最低者（并列随机），保留随机性
    attempts = cfg["generation"]["candidate_attempts_per_compound"]
    best, best_score = None, None
    for _ in range(attempts):
        cand = sorted(rng.sample(range(1, 34), 7))
        pop, _reason = compound_is_popular(cand, prev_reds)
        if pop:
            continue
        usage_cost = sum(usage.get(n, 0) for n in cand)
        score = (usage_cost, rng.random())
        if best_score is None or score < best_score:
            best, best_score = cand, score
    if best is None:  # 极端兜底：纯随机一组（概率极低）
        best = sorted(rng.sample(range(1, 34), 7))

    for n in best:
        usage[n] = usage.get(n, 0) + 1

    compound = {"reds": best, "blues": blues, "cost": cfg["budget_yuan_per_period"]}
    notes = expand_compound(best, blues)
    assert len(notes) == cfg["notes_per_period"] == 14

    new_state = {
        "rotation_offset": new_offset,
        "red_usage": {str(k): v for k, v in sorted(usage.items())},
        "periods": list(state.get("periods", [])) + [period_label],
    }
    result = {"compound_7x2": compound, "notes": notes}
    return result, new_state


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", default="auto",
                    help="'auto'（默认）=由历史库最后一期推下一期；也可显式传期号如 26140")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--official", action="store_true",
                    help="正式发号：写 outputs 正式文件、更新 latest_official.json、推进 state.json")
    ap.add_argument("--init-state", action="store_true",
                    help="只初始化 state.json（已存在则不覆盖）后退出")
    ap.add_argument("--output-dir", default=str(ROOT / "outputs"))
    args = ap.parse_args()

    cfg = load_config()
    state_path = ROOT / cfg["generation"]["blue_rotation"]["state_file"]

    if args.init_state:
        if state_path.exists():
            print(f"# state already exists, not overwritten: {state_path}")
        else:
            state_path.write_text(json.dumps(empty_state(), ensure_ascii=False, indent=2),
                                  encoding="utf-8")
            print(f"# state initialized: {state_path}")
        return

    rows = load_history_rows(cfg)
    period = next_period_label(cfg, rows) if args.period == "auto" else args.period
    # 防重复发号：同一期号已在 state.periods 中则拒绝再次 official 推进
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else None
    if args.official and state and period in state.get("periods", []):
        raise SystemExit(f"period {period} already generated as official; refusing duplicate")

    prev_reds = load_prev_reds(cfg, rows)
    result, new_state = generate_period(cfg, period, seed=args.seed,
                                        state=state, prev_reds=prev_reds)
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    compound = result["compound_7x2"]
    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "lottery": cfg["name"],
        "generator": "ssq-v3",
        "period": period,
        "official": bool(args.official),
        "cost_yuan": cfg["budget_yuan_per_period"],
        "notes_per_period": cfg["notes_per_period"],
        # 主推：7+2 复式（规范字段，复盘优先读这里展开判奖）
        "compound_7x2": compound,
        # 展开的 14 注单式（与 compound_7x2 严格一致，供逐注展示/核对）
        "notes": result["notes"],
        "structure": "7+2 compound (main bet): 7 reds x 2 blues = 14 expanded notes, ¥28",
    }
    outdir = Path(args.output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    kind = "official" if args.official else "demo"
    path = outdir / f"ssq-picks-v3-{period}-{kind}-{ts}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    print(f"# output_file: {path}")
    if args.official:
        (outdir / "latest_official.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        state_path.write_text(json.dumps(new_state, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        print(f"# official: latest_official -> {outdir / 'latest_official.json'}")
        print(f"# official: state advanced -> {state_path}")


if __name__ == "__main__":
    main()
