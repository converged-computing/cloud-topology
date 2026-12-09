#!/usr/bin/env python3
"""Have a model read every sampled file and record the request it makes.

One model call sequence per file through ingest-agent's read task. Each result is
appended to results/<model>.jsonl as it finishes, with the tokens, time and cost of that
file, so a run can be stopped and started again: files already read are skipped (pass
--retry-errors to try the failed ones again).

    python3 run.py --backend aws --model us.anthropic.claude-haiku-5-5 --limit 10     # pilot
    python3 run.py --backend aws --model us.anthropic.claude-haiku-5-5                # all of it

After every file it prints the money spent so far and what the whole set will cost at
that rate. --budget stops the run before a file that would take it past the amount.
"""

import argparse
import json
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backend", default="aws", help="behalf backend: aws (Bedrock), claude or gemini")
    ap.add_argument("--model", required=True)
    ap.add_argument("--samples", default=os.path.join(HERE, "samples.jsonl"))
    ap.add_argument("--limit", type=int, default=0, help="read only the first N samples (a pilot)")
    ap.add_argument("--budget", type=float, default=0, help="stop when this many dollars have been spent in this run")
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    args = ap.parse_args()

    from ingest_agent.tasks.read import read

    with open(args.samples, encoding="utf-8") as handle:
        samples = [json.loads(line) for line in handle]
    if args.limit:
        samples = samples[:args.limit]
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, re.sub(r"[^A-Za-z0-9._-]", "_", args.model) + ".jsonl")
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                done[row["id"]] = row["status"]
    todo = [s for s in samples if s["id"] not in done or (args.retry_errors and done[s["id"]] != "ok")]
    print(f"{len(samples)} samples, {len(samples) - len(todo)} already read, {len(todo)} to read; results in {path}")

    from importlib.metadata import PackageNotFoundError, version
    versions = {}
    for package in ("ingest-agent", "behalf", "strands-agents", "claude-agent-sdk"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            pass
    spent, started = 0.0, time.time()
    with open(path, "a", encoding="utf-8") as out:
        for n, sample in enumerate(todo, 1):
            if args.budget and n > 1 and spent + spent / (n - 1) > args.budget:
                print(f"stopping: the next file would pass the budget of ${args.budget:.2f}")
                break
            result = read(sample["kind"], sample["text"], args.backend, args.model)
            row = {"id": sample["id"], "model": args.model, "backend": args.backend, **result,
                   "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "versions": versions}
            out.write(json.dumps(row, default=str) + "\n")
            out.flush()
            spent += result["usage"].get("cost_usd") or 0
            print(f"\n[{n}/{len(todo)}] {sample['id']} {result['status']}; ${spent:.2f} so far, "
                  f"${spent / n:.4f} a file, about ${spent / n * len(todo):.2f} for these {len(todo)}; "
                  f"{(time.time() - started) / n:.1f} s a file", flush=True)


if __name__ == "__main__":
    main()
