#!/usr/bin/env python3
"""Give the agent each request in words and record where it says to run it.

For each request and repeat: the engine answers the structured request (timed, no model),
then the agent gets only the words. It reads them, proposes a jobspec, matches it with the
engine as many times as its budget allows, and records a recommendation. One line per run
goes to results/<model>.jsonl as soon as it finishes, so a stopped run resumes where it was.

    python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --limit 5     # pilot
    python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --repeat 3 --budget 60
"""

import argparse
import json
import os
import time

from truth import Engine

HERE = os.path.dirname(os.path.abspath(__file__))


def versions():
    out = {}
    for name in ("behalf", "ingest_agent", "strands", "boto3"):
        try:
            out[name] = __import__("importlib.metadata").metadata.version(name.replace("_", "-"))
        except Exception:
            pass
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backend", default="aws")
    ap.add_argument("--model", required=True)
    ap.add_argument("--requests", default=os.path.join(HERE, "requests.jsonl"))
    ap.add_argument("--repeat", type=int, default=1, help="runs of each request")
    ap.add_argument("--limit", type=int, default=0, help="only the first N requests (a pilot)")
    ap.add_argument("--max-matches", type=int, default=6, help="matches the agent may run on one request")
    ap.add_argument("--budget", type=float, default=0, help="stop when this many dollars are spent in this call")
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    args = ap.parse_args()
    from ingest_agent.tasks.place import place

    engine = Engine()
    with open(args.requests, encoding="utf-8") as handle:
        requests = [json.loads(line) for line in handle]
    if args.limit:
        requests = requests[:args.limit]
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, args.model.replace("/", "_") + ".jsonl")
    done = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        if args.retry_errors:
            rows = [r for r in rows if r["status"] == "ok"]
            with open(path, "w", encoding="utf-8") as handle:
                handle.writelines(json.dumps(r) + "\n" for r in rows)
        done = {(r["id"], r["repeat"]) for r in rows}
    spent, ran = 0.0, 0
    with open(path, "a", encoding="utf-8") as out:
        for repeat in range(1, args.repeat + 1):
            for request in requests:
                if (request["id"], repeat) in done:
                    continue
                if args.budget and spent >= args.budget:
                    print(f"budget of ${args.budget:.2f} reached after {ran} runs; run again to continue")
                    return
                answer = engine.answer(request["request"])
                result = place(request["text"], engine.db_path, engine.price_files, args.backend, args.model,
                               max_matches=args.max_matches)
                row = {"id": request["id"], "repeat": repeat, "model": args.model, "backend": args.backend,
                       "engine_seconds": round(answer["seconds"], 5), "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                       "versions": versions(), **result}
                out.write(json.dumps(row, default=str) + "\n")
                out.flush()
                ran += 1
                spent += (result["usage"] or {}).get("cost_usd") or 0
                record = result["record"] or {}
                print(f"[{ran}] {request['id']} #{repeat}: {result['status'][:40]} -> "
                      f"{record.get('provider', '')}/{record.get('machine_type') or 'nothing'}  "
                      f"${spent:.2f} so far", flush=True)
    print(f"done: {ran} runs, ${spent:.2f}")


if __name__ == "__main__":
    main()
