#!/usr/bin/env python3
"""Score the agent's placements against the engine's.

For every run: did the agent read the request the words state (nodes, and cores, GPUs and
memory per node), and is the offer it recommends one that holds the request, and the
cheapest such offer? Requests are judged against the engine's answer for the request as
drawn, not for whatever the agent proposed, so a misread request shows up as a wrong offer.

    python3 score.py        # every results/*.jsonl; writes report.md, report.json, differences.jsonl
"""

import argparse
import glob
import json
import os
from collections import Counter, defaultdict

from truth import Engine, judge

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ("nodes", "cores", "gpus", "memory_gb")


def read_as(agent, want):
    """How the request the agent settled on compares with the one in the words."""
    if not agent:
        return "no request"
    node = agent.get("node") or {}
    got = {"nodes": agent.get("nodes") or 1, "cores": node.get("cores") or 0, "gpus": node.get("gpus") or 0,
           "memory_gb": node.get("memory_gb") or 0}
    if all(got[f] == want[f] for f in FIELDS):
        extra = [k for k, v in (agent.get("where") or {}).items() if v] + (["gpu model"] if node.get("gpu") else [])
        return "exact, with added constraints" if extra else "exact"
    if all(got[f] >= want[f] for f in FIELDS):
        return "asks for more"
    return "asks for less" if all(got[f] <= want[f] for f in FIELDS) else "different"


def median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--requests", default=os.path.join(HERE, "requests.jsonl"))
    ap.add_argument("--results", default=os.path.join(HERE, "results"))
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--as-run", action="store_true",
                    help="score against the engine as it was when the runs were made, when it still counted "
                         "inference chips (Inferentia, Trainium) as GPUs; writes report-as-run.* files")
    args = ap.parse_args()
    suffix = ""
    if args.as_run:
        import ingest_agent.query
        ingest_agent.query.NOT_GPUS = ()
        suffix = "-as-run"
    engine = Engine()
    with open(args.requests, encoding="utf-8") as handle:
        requests = {r["id"]: r for r in map(json.loads, handle)}
    answers = {i: engine.answer(r["request"]) for i, r in requests.items()}
    report, differences = [], []
    for path in sorted(glob.glob(os.path.join(args.results, "*.jsonl"))):
        with open(path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        if not rows:
            continue
        verdicts, reads, ratios, picks = Counter(), Counter(), [], defaultdict(list)
        for row in rows:
            request, answer = requests[row["id"]], answers[row["id"]]
            if row["status"] != "ok":
                verdicts["failed"] += 1
                continue
            record = row["record"] or {}
            choice = (record["provider"], record["machine_type"]) if record.get("machine_type") else None
            verdict, ratio = judge(choice, answer, engine.price)
            how = read_as(row["request"], request["request"])
            verdicts[verdict] += 1
            reads[how] += 1
            picks[row["id"]].append(choice)
            if ratio is not None:
                ratios.append(ratio)
            if verdict not in ("cheapest", "right: nothing fits") or not how.startswith("exact"):
                differences.append({"id": row["id"], "repeat": row["repeat"], "model": row["model"], "text": request["text"],
                                    "request": request["request"], "agent_request": row["request"], "read": how,
                                    "verdict": verdict, "agent": choice, "engine": answer["best"],
                                    "price_over_cheapest": ratio, "reason": record.get("reason"),
                                    "changes": record.get("changes")})
        ok = [r for r in rows if r["status"] == "ok"]
        usage = [r["usage"] for r in ok]
        repeated = [p for p in picks.values() if len(p) > 1]
        report.append({
            "model": rows[0]["model"], "runs": len(rows), "requests": len({r["id"] for r in rows}),
            "verdicts": dict(verdicts), "request_read": dict(reads),
            "right_pct": round(100 * (verdicts["cheapest"] + verdicts["right: nothing fits"]) / len(rows), 1),
            "holds_pct": round(100 * (verdicts["cheapest"] + verdicts["fits, not the cheapest"]
                                      + verdicts["fits, price unknown"] + verdicts["right: nothing fits"]) / len(rows), 1),
            "median_price_over_cheapest": round(median(ratios), 3) if ratios else None,
            "worst_price_over_cheapest": round(max(ratios), 2) if ratios else None,
            "same_answer_every_repeat": f"{sum(1 for p in repeated if len(set(p)) == 1)} of {len(repeated)}" if repeated else "",
            "median_seconds": round(median([u["wall_seconds"] for u in usage]), 1),
            "p95_seconds": round(sorted(u["wall_seconds"] for u in usage)[int(0.95 * (len(usage) - 1))], 1) if usage else 0,
            "engine_median_ms": round(1000 * median([r["engine_seconds"] for r in rows]), 1),
            "turns_per_run": round(sum(u["turns"] for u in usage) / max(len(usage), 1), 1),
            "matches_per_run": round(sum(r.get("matches_used") or 0 for r in ok) / max(len(ok), 1), 1),
            "input_tokens_per_run": round(sum(u["input_tokens"] for u in usage) / max(len(usage), 1)),
            "output_tokens_per_run": round(sum(u["output_tokens"] for u in usage) / max(len(usage), 1)),
            "cost_usd": round(sum(u.get("cost_usd") or 0 for u in usage), 2),
            "cost_per_run_usd": round(sum(u.get("cost_usd") or 0 for u in usage) / max(len(usage), 1), 4),
        })
    with open(os.path.join(args.out, "report" + suffix + ".json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1)
    with open(os.path.join(args.out, "differences" + suffix + ".jsonl"), "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(d) + "\n" for d in differences)
    lines = ["| model | runs | cheapest, or rightly nothing | an offer that holds it | request read exactly | "
             "median price over cheapest | same answer every repeat | s a run | engine, ms | $ a run |", "|" + "---|" * 10]
    for r in report:
        exact = sum(n for how, n in r["request_read"].items() if how.startswith("exact"))
        lines.append(f"| {r['model']} | {r['runs']} | {r['right_pct']}% | {r['holds_pct']}% | "
                     f"{round(100 * exact / r['runs'], 1)}% | {r['median_price_over_cheapest']} | "
                     f"{r['same_answer_every_repeat']} | {r['median_seconds']} | {r['engine_median_ms']} | {r['cost_per_run_usd']} |")
    lines += ["", f"{len(differences)} runs that differ from the engine are listed in differences.jsonl."]
    with open(os.path.join(args.out, "report" + suffix + ".md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
