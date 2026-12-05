#!/usr/bin/env python3
"""双色球选号 v3 — 新写代码（不依赖、不导入任何 v2/迁移代码）。

原则：
- 纯随机打底：红球 6/33、蓝球 1/16 均匀随机；不用冷热/遗漏/走势加权。
- 覆盖优先：蓝球按期轮转（每期 14 注用互不相同的蓝球，跨期轮转，
  连续 2 期必覆盖全部 16 个蓝球）；红球同期低重叠 + 跨期均衡使用。
- 热门规避：拒绝少数明显热门形态（见 config.json 的 popularity_avoidance）。
  它不改变中奖概率，只降低一等/二等浮动奖被多人分奖的概率。
- 只有带 --official 的正式期次才推进 state.json 的轮转状态；
  演示/试跑不污染轮转。状态按期号记录，不按输出文件个数计数。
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
    """明确、可解释的热门形态过滤（与 config.json 一一对应）。"""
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
    """生成一期 14 注（¥28）。返回 (notes, new_state_offset)。
    state: {"rotation_offset": int, "red_usage": {str:int}, "periods": [period_label,...]}
    本函数不写文件；调用方决定是否以 official 身份保存状态。
    """
    rng = random.Random(seed)
    state = state or {"rotation_offset": 0, "red_usage": {}, "periods": []}
    offset = int(state.get("rotation_offset", 0))
    usage = {int(k): int(v) for k, v in state.get("red_usage", {}).items()}

    order = rotation_order(cfg)
    n_notes = cfg["notes_per_period"]
    # 蓝球：从轮转位置起取 14 个互不相同蓝球
    blues = [order[(offset + i) % 16] for i in range(n_notes)]
    new_offset = (offset + n_notes) % 16

    attempts = cfg["generation"]["candidate_attempts_per_note"]
    chosen_reds = []
    notes = []
    for idx in range(n_notes):
        best, best_score = None, None
        for _ in range(attempts):
            cand = sorted(rng.sample(range(1, 34), 6))
            pop, _reason = is_popular(cand, prev_reds)
            if pop:
                continue
            overlap = 0
            for prev in chosen_reds:
                overlap += len(set(cand) & set(prev))
            usage_cost = sum(usage.get(n, 0) for n in cand)
            # 首要压同期重叠，其次照顾跨期均衡；其余保持随机
            score = (overlap, usage_cost, rng.random())
            if best_score is None or score < best_score:
                best, best_score = cand, score
        if best is None:  # 极端兜底：纯随机一注
            best = sorted(rng.sample(range(1, 34), 6))
        chosen_reds.append(best)
        for n in best:
            usage[n] = usage.get(n, 0) + 1
        notes.append({"reds": best, "blue": blues[idx]})

    new_state = {
        "rotation_offset": new_offset,
        "red_usage": {str(k): v for k, v in sorted(usage.items())},
        "periods": list(state.get("periods", [])) + [period_label],
    }
    return notes, new_state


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
    notes, new_state = generate_period(cfg, period, seed=args.seed,
                                       state=state, prev_reds=prev_reds)
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "lottery": cfg["name"],
        "generator": "ssq-v3",
        "period": period,
        "official": bool(args.official),
        "cost_yuan": cfg["budget_yuan_per_period"],
        "notes_per_period": cfg["notes_per_period"],
        # v3 正式号码的规范字段：14 注独立单式（复盘读这里）
        "notes": notes,
        # 兼容字段：给习惯 main/backup 展示的下游看（前 2 注 main、其余 backup）
        "main": notes[:2],
        "backup": notes[2:],
        # 明确声明 v3 没有 7+2 复式，避免旧复盘误读
        "compound_7x2": None,
        "structure": "14 independent single notes (not a 7+2 compound)",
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
