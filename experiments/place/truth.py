"""The engine's answer for a request: the offers that hold it and the cheapest of them.

Shared by the place and pick experiments, so both are scored against the same thing:
ingest-agent's deterministic match over the cloud graphs, ranked by price.
"""

import glob
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "ingest-agent"))

from ingest_agent.engine import match  # noqa: E402
from ingest_agent.graphdb import GraphDB  # noqa: E402
from ingest_agent.models import Request  # noqa: E402
from ingest_agent.prices import Prices  # noqa: E402
from ingest_agent.tasks.pick import offers  # noqa: E402

DB = os.path.join(ROOT, "google", "graphdb", "graph.lbug")


def price_files():
    """provider -> price file, as the repository lays them out."""
    found = {}
    for provider, pattern in (("aws", "aws/projects/*/prices.json"), ("google-cloud", "google/projects/*/prices.json")):
        paths = sorted(glob.glob(os.path.join(ROOT, pattern)))
        if paths:
            found[provider] = paths[0]
    return found


class Engine:
    def __init__(self, db=DB, prices=None):
        self.db_path = db
        self.db = GraphDB(db)
        self.price_files = prices or price_files()
        self.prices = Prices()
        for provider, path in self.price_files.items():
            self.prices.load(f"{provider}={path}")
        self.catalog = offers(self.db, self.prices)
        self.price = {(r["provider"], r["machine_type"]): r["usd_per_node_hour"] for r in self.catalog}

    def answer(self, want):
        """What holds {nodes, cores, gpus, memory_gb}: the offers, the cheapest, and the time it took."""
        request = Request.from_dict({"nodes": want["nodes"], "node": {"cores": want["cores"], "gpus": want["gpus"],
                                                                      "memory_gb": want["memory_gb"]}})
        start = time.perf_counter()
        found = match(self.db, request, self.prices, "price")
        seconds = time.perf_counter() - start
        fits = [(c.provider, c.machine_type) for c in found]
        priced = [(self.price[k], k) for k in fits if self.price.get(k) is not None]
        best = min(priced) if priced else None
        return {"fits": set(fits), "n_fits": len(fits), "seconds": seconds,
                "best": list(best[1]) if best else None, "best_price": best[0] if best else None}


def judge(choice, answer, price):
    """One recommendation against the engine: (verdict, price over the cheapest or None).

    choice is (provider, machine_type), or None when the agent says nothing fits."""
    if choice is None:
        return ("right: nothing fits" if not answer["fits"] else "wrong: says nothing fits"), None
    if not answer["fits"]:
        return "wrong: names an offer when nothing fits", None
    if tuple(choice) not in answer["fits"]:
        return "wrong: the offer does not hold the request", None
    paid = price.get(tuple(choice))
    if paid is None or answer["best_price"] is None:
        return "fits, price unknown", None
    ratio = paid / answer["best_price"]
    return ("cheapest" if ratio <= 1.0001 else "fits, not the cheapest"), ratio
