#!/usr/bin/env python3
"""Score the offers the agent chose from the catalog against the engine's.

For every run: does the offer hold the request, and is it the cheapest that does? When no
offer holds the request, did the agent say so?

    python3 score.py        # every results/*.jsonl; writes report.md, report.json, differences.jsonl
"""

import argparse
import glob
import json
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "place"))

from truth import Engine, judge  # noqa: E402


def median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--requests", default=os.path.join(HERE, "..", "place", "requests.jsonl"))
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
        if args.results == os.path.join(HERE, "results"):  # the runs made on the first catalog
            args.results = os.path.join(HERE, "results-catalog-v1")
    engine = Engine()
    rows_by = {(r["provider"], r["machine_type"]): r for r in engine.catalog}
    with open(args.requests, encoding="utf-8") as handle:
        requests = {r["id"]: r for r in map(json.loads, handle)}
    answers = {i: engine.answer(r["request"]) for i, r in requests.items()}
    report, differences = [], []
    for path in sorted(glob.glob(os.path.join(args.results, "*.jsonl"))):
        with open(path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        if not rows:
            continue
        verdicts, ratios, picks, short = Counter(), [], defaultdict(list), Counter()
        for row in rows:
            request, answer = requests[row["id"]], answers[row["id"]]
            if row["status"] != "ok":
                verdicts["failed"] += 1
                continue
            choice = None if row["choice"]["none"] else (row["choice"]["provider"], row["choice"]["machine_type"])
            verdict, ratio = judge(choice, answer, engine.price)
            verdicts[verdict] += 1
            picks[row["id"]].append(choice)
            if ratio is not None:
                ratios.append(ratio)
            if verdict in ("cheapest", "right: nothing fits"):
                continue
            offer, want = rows_by.get(choice) if choice else None, request["request"]
            lacking = []
            if offer and verdict.startswith("wrong: the offer"):
                lacking = [name for name, have, need in (("cores", offer["cores"], want["cores"]),
                                                         ("memory", offer["memory_gb"], want["memory_gb"]),
                                                         ("nodes", offer["max_nodes"], want["nodes"])) if have < need]
                if (offer["gpus"] < want["gpus"]) or (not want["gpus"] and offer["gpus"]):
                    lacking.append("gpus")
                for name in lacking:
                    short[name] += 1
            differences.append({"id": row["id"], "repeat": row["repeat"], "model": row["model"], "request": want,
                                "verdict": verdict, "agent": choice, "agent_offer": offer, "short_in": lacking,
                                "engine": answer["best"], "offers_that_fit": answer["n_fits"],
                                "price_over_cheapest": ratio})
        usage = [r["usage"] for r in rows if r["status"] == "ok"]
        repeated = [p for p in picks.values() if len(p) > 1]
        fits = verdicts["cheapest"] + verdicts["fits, not the cheapest"] + verdicts["fits, price unknown"]
        report.append({
            "model": rows[0]["model"], "runs": len(rows), "requests": len({r["id"] for r in rows}),
            "catalog_offers": rows[0].get("catalog_offers"), "verdicts": dict(verdicts),
            "right_pct": round(100 * (verdicts["cheapest"] + verdicts["right: nothing fits"]) / len(rows), 1),
            "holds_pct": round(100 * (fits + verdicts["right: nothing fits"]) / len(rows), 1),
            "what_the_wrong_offers_lack": dict(short),
            "median_price_over_cheapest": round(median(ratios), 3) if ratios else None,
            "worst_price_over_cheapest": round(max(ratios), 2) if ratios else None,
            "same_answer_every_repeat": f"{sum(1 for p in repeated if len(set(p)) == 1)} of {len(repeated)}" if repeated else "",
            "median_seconds": round(median([u["wall_seconds"] for u in usage]), 1),
            "p95_seconds": round(sorted(u["wall_seconds"] for u in usage)[int(0.95 * (len(usage) - 1))], 1) if usage else 0,
            "engine_median_ms": round(1000 * median([r["engine_seconds"] for r in rows]), 1),
            "turns_per_run": round(sum(u["turns"] for u in usage) / max(len(usage), 1), 1),
            "input_tokens_per_run": round(sum(u["input_tokens"] for u in usage) / max(len(usage), 1)),
            "output_tokens_per_run": round(sum(u["output_tokens"] for u in usage) / max(len(usage), 1)),
            "cost_usd": round(sum(u.get("cost_usd") or 0 for u in usage), 2),
            "cost_per_run_usd": round(sum(u.get("cost_usd") or 0 for u in usage) / max(len(usage), 1), 4),
        })
    with open(os.path.join(args.out, "report" + suffix + ".json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1)
    with open(os.path.join(args.out, "differences" + suffix + ".jsonl"), "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(d) + "\n" for d in differences)
    lines = ["| model | runs | cheapest, or rightly nothing | an offer that holds it | median price over cheapest | "
             "worst | same answer every repeat | s a run | engine, ms | $ a run |", "|" + "---|" * 10]
    for r in report:
        lines.append(f"| {r['model']} | {r['runs']} | {r['right_pct']}% | {r['holds_pct']}% | "
                     f"{r['median_price_over_cheapest']} | {r['worst_price_over_cheapest']} | "
                     f"{r['same_answer_every_repeat']} | {r['median_seconds']} | {r['engine_median_ms']} | {r['cost_per_run_usd']} |")
    lines += ["", f"{len(differences)} runs that differ from the engine are listed in differences.jsonl."]
    with open(os.path.join(args.out, "report" + suffix + ".md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
