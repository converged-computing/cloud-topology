#!/usr/bin/env python3
"""Time the parsers on the files the models read.

The same work the model is asked for, done by fixed rules: find which scheduler or
workload kind the file is for, parse its directives or documents, and build the shape.
Each file is read --repeat times and its fastest time kept. No model is involved, so
this costs nothing and can be run anywhere the two harvesters are checked out.

    python3 parser_time.py --jobscripts <jobscript-harvester> --manifests <harvester>

Writes parser_times.json (seconds per file id), which score.py puts beside the models.
The two harvesters have modules of the same names, so each corpus is timed in its own
process.
"""

import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def one_corpus(harvester, corpus, samples, repeat):
    sys.path.insert(0, os.path.join(harvester, "experiments", "shapes"))
    sys.path.insert(0, harvester)
    import detect
    import parse
    import shape

    out = {}
    with open(samples, encoding="utf-8") as handle:
        for line in handle:
            sample = json.loads(line)
            if sample["corpus"] != corpus:
                continue
            best = None
            for _ in range(repeat):
                start = time.perf_counter()
                found = parse.parse(sample["text"], detect.managers(detect.detect(sample["text"])))
                for labels in found.values():
                    if corpus == "k8s":
                        for workload in labels.get("workloads") or []:
                            shape.shape(workload)
                    else:
                        shape.shape(labels)
                took = time.perf_counter() - start
                best = took if best is None else min(best, took)
            out[sample["id"]] = best
    json.dump(out, sys.stdout)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--jobscripts", help="jobscript-harvester checkout")
    ap.add_argument("--manifests", help="manifest harvester checkout")
    ap.add_argument("--samples", default=os.path.join(HERE, "samples.jsonl"))
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--out", default=os.path.join(HERE, "parser_times.json"))
    ap.add_argument("--corpus", help=argparse.SUPPRESS)  # set when re-run for one corpus
    args = ap.parse_args()
    if args.corpus:
        one_corpus(args.jobscripts or args.manifests, args.corpus, args.samples, args.repeat)
        return
    times = {}
    for corpus, flag, path in (("hpc", "--jobscripts", args.jobscripts), ("k8s", "--manifests", args.manifests)):
        if not path:
            continue
        run = subprocess.run([sys.executable, os.path.abspath(__file__), flag, path, "--corpus", corpus,
                              "--samples", args.samples, "--repeat", str(args.repeat)],
                             capture_output=True, text=True, check=True)
        got = json.loads(run.stdout)
        times.update(got)
        ms = sorted(v * 1000 for v in got.values())
        print(f"{corpus}: {len(got)} files, median {ms[len(ms) // 2]:.3f} ms, p95 {ms[int(0.95 * len(ms))]:.3f} ms, "
              f"slowest {ms[-1]:.1f} ms")
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(times, handle)


if __name__ == "__main__":
    main()
