#!/usr/bin/env python3
"""Draw the files the agent will read, with what the parser read from each.

From each corpus: files whose shape requests something, and a smaller number that
request nothing (to see whether the agent invents a request). Only files with exactly
one shape are used (a script written for one scheduler, a manifest with one workload),
so there is one request per file to compare, and files over --max-bytes are left out to
bound the cost. The draw is uniform within each group and fixed by --seed.

Writes samples.jsonl: id, corpus, kind, the file's text, and the parser's totals with
the list of counts it had to assume.

    python3 sample.py --jobscripts <jobscript-harvester> --manifests <harvester>
"""

import argparse
import csv
import gzip
import json
import os
import random
import sqlite3
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ASSUMED = {"groups": "groups", "tasks": "tasks", "cores": "cores", "gpus": "gpus", "memory": "memory_mib"}


def number(text):
    if text in ("", None):
        return None
    value = float(text)
    return int(value) if value == int(value) else value


def gold(row):
    totals = {"groups": number(row["groups"]), "tasks": number(row["tasks"]), "cores": number(row["cores"]),
              "gpus": number(row["gpus"]) or None, "memory_mib": number(row["memory_mib"]),
              "duration_seconds": number(row["duration"])}
    return {"totals": totals, "assumed": sorted(ASSUMED[a] for a in row["assumed"].split() if a in ASSUMED),
            "shape": row["exact"], "jobspec": json.loads(row["jobspec"]) if row["jobspec"] else None}


def draw(shapes, database, corpus, kind, resourced, empty, max_bytes, rng):
    per_blob = Counter()
    with gzip.open(shapes, "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            per_blob[row["blob_sha"]] += 1
    db = sqlite3.connect(database)
    sizes = dict(db.execute("SELECT blob_sha, size FROM blobs"))
    pools = {True: [], False: []}
    seen = {True: 0, False: 0}
    want = {True: resourced, False: empty}
    with gzip.open(shapes, "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            sha = row["blob_sha"]
            if per_blob[sha] != 1 or not row["jobspec"] or sizes.get(sha, max_bytes + 1) > max_bytes:
                continue
            group = bool(row["specified"].strip())
            seen[group] += 1
            if len(pools[group]) < want[group]:
                pools[group].append(row)
            elif (j := rng.randrange(seen[group])) < want[group]:
                pools[group][j] = row
    out = []
    for group, rows in pools.items():
        for row in rows:
            (text,) = db.execute("SELECT content FROM blobs WHERE blob_sha = ?", (row["blob_sha"],)).fetchone()
            label = row.get("manager") or row.get("kind") or ""
            out.append({"id": f"{corpus}-{row['blob_sha'][:12]}", "corpus": corpus, "kind": kind, "source": label,
                        "requests_something": group, "text": text, "gold": gold(row)})
    print(f"{corpus}: {len(pools[True])} of {seen[True]:,} that request something, "
          f"{len(pools[False])} of {seen[False]:,} that request nothing")
    return out


def refresh(path, shapes_by_corpus):
    """Keep the files already drawn and read again what the parser says of each.

    For when a parser is fixed after the models have read the sample: the files, and so
    the models' answers, stay as they are.
    """
    with open(path, encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle]
    wanted = {(r["corpus"], r["id"].split("-", 1)[1]): r for r in rows}
    seen = Counter()
    for corpus, shapes in shapes_by_corpus.items():
        with gzip.open(shapes, "rt", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                sample = wanted.get((corpus, row["blob_sha"][:12]))
                if sample is None:
                    continue
                seen[sample["id"]] += 1
                new = gold(row)
                if new != sample["gold"]:
                    seen["changed " + corpus] += 1
                sample["gold"], sample["requests_something"] = new, bool(row["specified"].strip())
    missing = [r["id"] for r in rows if seen[r["id"]] != 1]
    if missing:
        raise SystemExit(f"{len(missing)} files no longer have exactly one shape: {missing[:5]}")
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")
    print(f"refreshed {len(rows)} files; the parser's answer changed for {seen['changed hpc']} jobscripts "
          f"and {seen['changed k8s']} manifests")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true",
                    help="keep the files in --out and read again what the parser says of each")
    ap.add_argument("--jobscripts", required=True, help="jobscript-harvester checkout (harvest.sqlite, experiments/shapes/data)")
    ap.add_argument("--manifests", required=True, help="manifest harvester checkout (manifests.sqlite, experiments/shapes/data)")
    ap.add_argument("--resourced", type=int, default=450)
    ap.add_argument("--empty", type=int, default=50)
    ap.add_argument("--max-bytes", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=os.path.join(HERE, "samples.jsonl"))
    args = ap.parse_args()
    csv.field_size_limit(1 << 24)
    rng = random.Random(args.seed)
    shapes = os.path.join("experiments", "shapes", "data", "shapes.csv.gz")
    if args.refresh:
        refresh(args.out, {"hpc": os.path.join(args.jobscripts, shapes), "k8s": os.path.join(args.manifests, shapes)})
        return
    rows = draw(os.path.join(args.jobscripts, shapes), os.path.join(args.jobscripts, "harvest.sqlite"),
                "hpc", "jobscript", args.resourced, args.empty, args.max_bytes, rng)
    rows += draw(os.path.join(args.manifests, shapes), os.path.join(args.manifests, "manifests.sqlite"),
                 "k8s", "manifest", args.resourced, args.empty, args.max_bytes, rng)
    rng.shuffle(rows)  # so that a pilot of the first N covers both corpora
    with open(args.out, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")
    chars = sum(len(r["text"]) for r in rows)
    print(f"wrote {len(rows)} samples, {chars / len(rows):,.0f} characters a file on average, to {args.out}")


if __name__ == "__main__":
    main()
