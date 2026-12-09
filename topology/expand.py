#!/usr/bin/env python3
"""Expand the machine-type catalogs into one queryable resource graph.

Every record under {aws,google}/data/machine-types/ becomes a containment
subtree of a single graph rooted at one cluster vertex:

  cluster0 -> cloud (aws, gcp) -> instance type -> core / gpu / nic / memory

The catalogs carry no socket or NUMA information, so there is no socket
level: what the catalog does not say is never invented, and every field that
is missing or derived is listed per instance under "assumed" (same
convention as jobscript-harvester shapes).

Outputs under topology/graphs/:

  cloud-jgf.json     the composed graph in JSON Graph Format, Fluxion-style
                     (vertices carry type/basename/size/unit and
                     paths.containment; edges are containment relations),
                     queryable across both clouds at once
  instances.jsonl    one row per instance type with the same facts as flat
                     columns, for vectorized matching

GPU compute capability (sm) is derived from the accelerator model name with
the table below; models not in the table get capability null (and an
"assumed" note), never a guess.

Usage:
  python3 topology/expand.py [--root .] [--out topology/graphs]
"""

import argparse
import glob
import json
import os

# model substring (lowercase) -> SASS compute capability major.minor
NVIDIA_SM = [
    ("gb300", "10.3"), ("b300", "10.3"), ("gb200", "10.0"), ("b200", "10.0"),
    ("rtx pro", "12.0"), ("rtx-pro", "12.0"),
    ("h200", "9.0"), ("h100", "9.0"),
    ("l40s", "8.9"), ("l4", "8.9"),
    ("a10g", "8.6"), ("a100", "8.0"),
    ("t4g", "7.5"), ("t4", "7.5"),
    ("v100", "7.0"), ("p100", "6.0"), ("p4", "6.1"),
    ("m60", "5.2"), ("k80", "3.7"),
]
AMD_GFX = {"radeon pro v520": "gfx1011"}


def accelerator_facts(acc):
    """(vendor, model, sm_or_gfx) for one accelerator record."""
    name = " ".join(str(acc.get(k, "")) for k in
                    ("manufacturer", "name", "type")).lower()
    if "nvidia" in name:
        for frag, sm in NVIDIA_SM:
            if frag in name:
                return "nvidia", frag, sm
        return "nvidia", name.strip(), None
    for frag, gfx in AMD_GFX.items():
        if frag in name:
            return "amd", frag, gfx
    if "amd" in name or "radeon" in name:
        return "amd", name.strip(), None
    return "other", name.strip(), None


def flatten(record, cloud):
    """Flat facts row for one machine-type record."""
    assumed = []
    arch = (record.get("architecture") or "").lower()
    arch = {"x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(
        arch, arch)
    if not arch:
        arch = "amd64"
        assumed.append("architecture")

    vcpus = record.get("vcpus")
    cores = record.get("cores")
    if cores is None:
        cores = vcpus  # GCP publishes vcpus only
        assumed.append("cores")

    # An accelerator that is neither NVIDIA nor AMD is not a GPU: Inferentia
    # and Trainium chips and TPUs run inference or one framework. They are
    # kept, as accelerators, so a request for GPUs is not met by them.
    gpus, accelerators = [], []
    for acc in record.get("accelerators") or []:
        vendor, model, cap = accelerator_facts(acc)
        if vendor == "other":
            accelerators.append({"model": model, "count": acc.get("count", 1),
                                 "memory_mib": acc.get("memory_mib")})
            continue
        if cap is None:
            assumed.append(f"capability:{model}")
        gpus.append({"vendor": vendor, "model": model, "capability": cap,
                     "count": acc.get("count", 1),
                     "memory_mib": acc.get("memory_mib")})

    net = record.get("network") or {}
    cards = net.get("cards")
    if cards is None and net:
        assumed.append("network_cards")
    nics = [{"gbps": c.get("peak_gbps"), "efa": bool(c.get("efa"))}
            for c in cards or []]
    if not nics and net.get("efa_supported"):
        nics = [{"gbps": None, "efa": True}]

    return {"name": record["name"], "cloud": cloud,
            "family": record.get("family"), "arch": arch, "vcpus": vcpus,
            "cores": cores, "threads_per_core": record.get("threads_per_core"),
            "memory_mb": record.get("memory_mb"), "gpus": gpus,
            "accelerators": accelerators, "nics": nics,
            "efa": any(n["efa"] for n in nics), "assumed": assumed}


def add_subtree(row, nodes, edges):
    """Add one instance type's containment subtree under its cloud vertex."""
    path = f"/cluster0/{row['cloud']}/{row['name']}"
    iid = f"{row['cloud']}/{row['name']}"
    nodes.append({"id": iid, "metadata": {
        "type": "node", "basename": row["family"] or row["name"],
        "name": row["name"], "cloud": row["cloud"], "arch": row["arch"],
        "size": 1, "unit": "", "paths": {"containment": path}}})
    edges.append({"source": row["cloud"], "target": iid, "metadata": {
        "subsystem": "containment", "relation": "contains"}})

    def child(suffix, vtype, size, unit="", **meta):
        vid = f"{iid}/{suffix}"
        nodes.append({"id": vid, "metadata": {
            "type": vtype, "basename": vtype, "name": suffix,
            "size": size, "unit": unit, **meta,
            "paths": {"containment": f"{path}/{suffix}"}}})
        edges.append({"source": iid, "target": vid, "metadata": {
            "subsystem": "containment", "relation": "contains"}})

    if row["cores"]:
        child("core0", "core", row["cores"],
              threads_per_core=row["threads_per_core"])
    if row["memory_mb"]:
        child("memory0", "memory", row["memory_mb"], "MB")
    for i, g in enumerate(row["gpus"]):
        child(f"gpu{i}", "gpu", g["count"], vendor=g["vendor"],
              model=g["model"], capability=g["capability"],
              memory_mib=g["memory_mib"])
    for i, a in enumerate(row["accelerators"]):
        child(f"accelerator{i}", "accelerator", a["count"], model=a["model"],
              memory_mib=a["memory_mib"])
    for i, n in enumerate(row["nics"]):
        child(f"nic{i}", "nic", 1, gbps=n["gbps"], efa=n["efa"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", default="topology/graphs")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    nodes = [{"id": "cluster0", "metadata": {
        "type": "cluster", "basename": "cluster", "name": "cluster0",
        "size": 1, "unit": "", "paths": {"containment": "/cluster0"}}}]
    edges = []
    rows = []
    for cloud, sub in (("aws", "aws"), ("gcp", "google")):
        nodes.append({"id": cloud, "metadata": {
            "type": "cloud", "basename": "cloud", "name": cloud, "size": 1,
            "unit": "", "paths": {"containment": f"/cluster0/{cloud}"}}})
        edges.append({"source": "cluster0", "target": cloud, "metadata": {
            "subsystem": "containment", "relation": "contains"}})
        n = 0
        for p in sorted(glob.glob(os.path.join(
                args.root, sub, "data", "machine-types", "*.json"))):
            row = flatten(json.load(open(p)), cloud)
            rows.append(row)
            add_subtree(row, nodes, edges)
            n += 1
        print(f"{cloud}: {n} instance types")

    with open(os.path.join(args.out, "cloud-jgf.json"), "w") as f:
        json.dump({"graph": {"nodes": nodes, "edges": edges}}, f, indent=1)
    with open(os.path.join(args.out, "instances.jsonl"), "w") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    n_ass = sum(bool(r["assumed"]) for r in rows)
    print(f"one graph: {len(nodes)} vertices, {len(edges)} edges; "
          f"{len(rows)} instance types ({n_ass} with assumed fields)")


if __name__ == "__main__":
    main()
