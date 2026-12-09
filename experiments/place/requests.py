#!/usr/bin/env python3
"""Draw real request shapes from the two corpora and say each one in words.

Each request is a shape someone wrote (a jobscript's, or a Kubernetes workload's), reduced
to what the cloud graphs can be asked: how many nodes, and per node the cores, GPUs and
memory. A Kubernetes pod is taken as one node, a part of a core is rounded up to one core,
and memory to whole GB. The draw is uniform over files within four groups (jobscripts with
and without a GPU, workloads with and without), without repeating a request, so common
shapes are likely and rare ones possible.

The words are written by fixed templates, not by people: the same numbers, phrased four
ways, one of them giving the cores as a total over the nodes. That is a limit of the
experiment and is stated in its README.

    python3 requests.py --jobscripts <jobscript-harvester> --manifests <harvester>

Writes requests.jsonl: id, source, the request (nodes, cores, gpus, memory_gb), the words,
and what the engine says (how many offers hold it and the cheapest).
"""

import argparse
import csv
import gzip
import json
import math
import os
import random

from truth import Engine

HERE = os.path.dirname(os.path.abspath(__file__))
SHAPES = os.path.join("experiments", "shapes", "data", "shapes.csv.gz")
GROUPS = (("hpc", False, 20), ("hpc", True, 10), ("k8s", False, 15), ("k8s", True, 15))
UNFIT = 5       # more requests, from jobscripts, that no offer in the catalog can hold
UNFIT_TRIES = 4000


def number(text):
    return float(text) if text not in ("", None) else None


def request_of(row):
    """{nodes, cores, gpus, memory_gb} for a shape row, or None when it does not say enough."""
    cores, groups = number(row["cores"]), number(row["groups"])
    if not cores or "cores" in row["assumed"].split() or (groups is not None and groups < 1):
        return None
    nodes = int(groups or 1)
    gpus, memory = number(row["gpus"]) or 0, number(row["memory_mib"])
    if cores / nodes > 10000 or (gpus and gpus % nodes):
        return None
    return {"nodes": nodes, "cores": max(1, math.ceil(cores / nodes)), "gpus": int(gpus // nodes),
            "memory_gb": math.ceil(memory / nodes / 1024) if memory else 0}


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def words(want, rng):
    """The request as a user might type it."""
    n, c, g, m = want["nodes"], want["cores"], want["gpus"], want["memory_gb"]
    parts = [plural(c, "core")] + ([plural(g, "GPU")] if g else []) + ([f"{m} GB of memory"] if m else [])
    each = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
    forms = [
        f"I need {plural(n, 'node')}{', each' if n > 1 else ''} with {each}. Where is the cheapest place to run this?",
        f"Looking for the cheapest option for a job on {plural(n, 'machine')}. Every machine needs {each}.",
        f"{n}x {'node' if n == 1 else 'nodes'}: " + ", ".join(parts[:2 if g else 1] + ([f"{m} GB RAM"] if m else []))
        + " per node. Cheapest offer please.",
    ]
    if n > 1:
        rest = ([f"{plural(g, 'GPU')} on every node"] if g else []) + ([f"{m} GB of memory on every node"] if m else [])
        forms.append(f"A job with {n * c} cores in total, spread evenly over {n} nodes"
                     + (", with " + " and ".join(rest) if rest else "") + ". What is the cheapest way to run it?")
    return rng.choice(forms)


def draw(path, corpus, rng, taken):
    """Rows of one corpus in random order, as (gpu?, request, file)."""
    rows = []
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            want = request_of(row)
            if want:
                rows.append((bool(want["gpus"]), want, row["blob_sha"][:12]))
    rng.shuffle(rows)
    for gpu, want, sha in rows:
        key = tuple(want.values())
        if key not in taken:
            yield gpu, want, sha, key


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobscripts", required=True, help="jobscript-harvester checkout")
    ap.add_argument("--manifests", required=True, help="manifest harvester checkout")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=os.path.join(HERE, "requests.jsonl"))
    args = ap.parse_args()
    csv.field_size_limit(1 << 24)
    rng = random.Random(args.seed)
    engine = Engine()
    taken, out = set(), []
    for corpus, path in (("hpc", args.jobscripts), ("k8s", args.manifests)):
        need = {gpu: n for c, gpu, n in GROUPS if c == corpus}
        for gpu, want, sha, key in draw(os.path.join(path, SHAPES), corpus, rng, taken):
            if not need[gpu]:
                if not any(need.values()):
                    break
                continue
            need[gpu] -= 1
            taken.add(key)
            answer = engine.answer(want)
            out.append({"id": f"{corpus}-{sha}", "source": corpus, "request": want, "text": words(want, rng),
                        "engine": {"offers_that_fit": answer["n_fits"], "cheapest": answer["best"],
                                   "usd_per_node_hour": answer["best_price"]}})
    # Requests nothing can hold, to see whether the agent says so: the first found among the jobscripts.
    found = tries = 0
    for gpu, want, sha, key in draw(os.path.join(args.jobscripts, SHAPES), "hpc", rng, taken):
        if found == UNFIT or tries == UNFIT_TRIES:
            break
        if want["nodes"] * want["cores"] < 64:   # small requests always fit; do not spend a match on them
            continue
        tries += 1
        answer = engine.answer(want)
        if answer["n_fits"]:
            continue
        found += 1
        taken.add(key)
        out.append({"id": f"hpc-{sha}", "source": "hpc", "request": want, "text": words(want, rng),
                    "engine": {"offers_that_fit": 0, "cheapest": None, "usd_per_node_hour": None}})
    rng.shuffle(out)  # so a pilot of the first N covers both corpora
    with open(args.out, "w", encoding="utf-8") as handle:
        for row in out:
            handle.write(json.dumps(row) + "\n")
    none = sum(1 for r in out if not r["engine"]["offers_that_fit"])
    print(f"wrote {len(out)} requests to {args.out}; nothing in the catalog holds {none} of them")


if __name__ == "__main__":
    main()
