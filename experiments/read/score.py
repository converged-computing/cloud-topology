#!/usr/bin/env python3
"""Score what the models read against what the parsers read.

For each total (groups, tasks, cores, GPUs, memory, run time) of each file:

  right      the parser found it in the file and the model gives the same number
  missed     the parser found it and the model gives null
  wrong      both give a number and they differ
  unstated   the parser did not find it and the model gives null
  default    the parser had to assume it, and the model gives the parser's default
  invented   the parser did not find it and the model gives some other number

A file is read exactly when every total is right, unstated or default. Numbers agree
within 1%, so that rounding a memory size does not count as a difference.

A difference is a disagreement between two readers, not proof the model is wrong: the
parser follows fixed rules and has its own gaps. disagreements.jsonl lists every one,
with the file's id, for reading by hand.

    python3 score.py            # every results/*.jsonl; writes report.md and report.json
"""

import argparse
import glob
import json
import os
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ("groups", "tasks", "cores", "gpus", "memory_mib", "duration_seconds")
GOOD = ("right", "unstated", "default")


def same(a, b):
    return abs(a - b) <= max(0.01 * abs(b), 1e-9)


COUNT_WORDS = ("replicas", "parallelism", "completions", "numnodes", "size:", "workers")


def unwritten_count(sample):
    """A manifest whose one pod is Kubernetes' default: nothing in the file sets a count.

    The manifest parser fills in the default of 1 without saying it assumed it, so a
    model that reports no count for such a file has read it correctly.
    """
    text = sample["text"].lower()
    return (sample["corpus"] == "k8s" and sample["gold"]["totals"].get("groups") == 1
            and not any(word in text for word in COUNT_WORDS))


def judge(field, gold, model, default_count=False):
    """One total of one file."""
    want, got = gold["totals"].get(field), model.get(field)
    if field == "gpus":
        want, got = want or None, got or None
    assumed = field in gold["assumed"] or (field == "groups" and default_count)
    if want is None or assumed:
        if got is None:
            return "unstated"
        return "default" if want is not None and same(got, want) else "invented"
    if got is None:
        return "missed"
    return "right" if same(got, want) else "wrong"


def median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--samples", default=os.path.join(HERE, "samples.jsonl"))
    ap.add_argument("--results", default=os.path.join(HERE, "results"))
    ap.add_argument("--out", default=HERE)
    args = ap.parse_args()
    with open(args.samples, encoding="utf-8") as handle:
        samples = {s["id"]: s for s in map(json.loads, handle)}

    parser_times = {}
    if os.path.exists(os.path.join(args.out, "parser_times.json")):
        with open(os.path.join(args.out, "parser_times.json"), encoding="utf-8") as handle:
            parser_times = json.load(handle)

    report, disagreements = [], []
    for path in sorted(glob.glob(os.path.join(args.results, "*.jsonl"))):
        latest = {}
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row["id"] in samples and (row["id"] not in latest or row["status"] == "ok"):
                    latest[row["id"]] = row
        by_corpus = defaultdict(list)
        for row in latest.values():
            by_corpus[samples[row["id"]]["corpus"]].append(row)
        for corpus, rows in sorted(by_corpus.items()):
            fields = {f: Counter() for f in FIELDS}
            exact = failed = invented_when_empty = empty = 0
            for row in rows:
                sample = samples[row["id"]]
                if row["status"] != "ok" or not row.get("recorded"):
                    failed += 1
                    continue
                verdicts = {f: judge(f, sample["gold"], row["recorded"]["totals"], unwritten_count(sample)) for f in FIELDS}
                for f, v in verdicts.items():
                    fields[f][v] += 1
                ok = all(v in GOOD for v in verdicts.values())
                exact += ok
                if not sample["requests_something"]:
                    empty += 1
                    invented_when_empty += any(v == "invented" for v in verdicts.values())
                if not ok:
                    disagreements.append({"id": row["id"], "model": row["model"], "corpus": corpus,
                                          "source": sample["source"],
                                          "differs": {f: {"verdict": v, "parser": sample["gold"]["totals"].get(f),
                                                          "model": row["recorded"]["totals"].get(f)}
                                                      for f, v in verdicts.items() if v not in GOOD},
                                          "parser_shape": sample["gold"]["shape"]})
            usage = [r["usage"] for r in rows]
            read = len(rows) - failed
            report.append({
                "model": rows[0]["model"], "corpus": corpus, "files": len(rows), "failed": failed,
                "read_exactly_pct": round(100 * exact / read, 1) if read else None,
                "invented_a_request_where_none": f"{invented_when_empty} of {empty}",
                "fields": {f: {**{k: c[k] for k in ("right", "missed", "wrong", "unstated", "default", "invented")},
                               "right_pct_of_stated": round(100 * c["right"] / stated, 1)
                               if (stated := c["right"] + c["missed"] + c["wrong"]) else None}
                           for f, c in fields.items()},
                "cost_usd": round(sum(u.get("cost_usd") or 0 for u in usage), 2),
                "cost_per_file_usd": round(sum(u.get("cost_usd") or 0 for u in usage) / len(rows), 4),
                "median_seconds": median([u.get("wall_seconds") or 0 for u in usage]),
                "p95_seconds": sorted(u.get("wall_seconds") or 0 for u in usage)[int(0.95 * (len(usage) - 1))],
                "median_api_seconds": median([(u.get("api_ms") or 0) / 1000 for u in usage]),
                "parser_median_ms": round(1000 * median([parser_times[r["id"]] for r in rows if r["id"] in parser_times]), 3)
                if parser_times else None,
                "turns_per_file": round(sum(u.get("turns") or 0 for u in usage) / len(rows), 2),
                "input_tokens_per_file": round(sum(u.get("input_tokens") or 0 for u in usage) / len(rows)),
                "output_tokens_per_file": round(sum(u.get("output_tokens") or 0 for u in usage) / len(rows)),
                "calls_per_file": round(sum(r.get("calls") or 0 for r in rows) / len(rows), 2)})

    with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=1)
    with open(os.path.join(args.out, "disagreements.jsonl"), "w", encoding="utf-8") as handle:
        for d in disagreements:
            handle.write(json.dumps(d) + "\n")
    lines = ["| model | corpus | files | failed | read exactly | " + " | ".join(FIELDS) + " | $ a file | s a file | parser, ms a file |",
             "|---|---|---|---|---|" + "---|" * len(FIELDS) + "---|---|---|"]
    for r in report:
        cells = " | ".join("" if r["fields"][f]["right_pct_of_stated"] is None else f"{r['fields'][f]['right_pct_of_stated']}%"
                           for f in FIELDS)
        lines.append(f"| {r['model']} | {r['corpus']} | {r['files']} | {r['failed']} | {r['read_exactly_pct']}% | "
                     f"{cells} | {r['cost_per_file_usd']} | {r['median_seconds']} | {r['parser_median_ms'] or ''} |")
    lines += ["", "Per total: the share the model got right of those the parser found stated in the file.",
              f"{len(disagreements)} disagreements are listed in disagreements.jsonl."]
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
