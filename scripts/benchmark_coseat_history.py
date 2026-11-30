"""Reproducible v2 long-history domain benchmark; never touches real user data.

Run: python scripts/benchmark_coseat_history.py --sizes 1000 10000 100000
This is a SQLite/domain benchmark, not an HTTP/browser/Harness benchmark.
"""
import argparse
import json
import platform
from pathlib import Path
import sqlite3
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.coseat.db import Store
from backend.coseat import service


def quantiles(samples):
    ordered = sorted(samples)
    def q(p):
        return round(ordered[min(len(ordered) - 1, max(0, int(p * len(ordered) + .999999) - 1))], 3)
    return {"p50_ms": round(statistics.median(ordered), 3), "p95_ms": q(.95),
            "p99_ms": q(.99), "max_ms": round(ordered[-1], 3)}


def timed_reads(store, owner, goal_id, count, boundary, mode):
    times = []
    for _ in range(count):
        start = time.perf_counter_ns()
        with store.transaction() as db:
            if mode == "latest":
                page = service.message_page(db, owner, goal_id)
            elif mode == "older":
                page = service.message_page(db, owner, goal_id, before=boundary)
            else:
                page = service.message_page(db, owner, goal_id, after=boundary)
        times.append((time.perf_counter_ns() - start) / 1e6)
        if not page["items"] or len(page["items"]) > 50:
            raise AssertionError("unexpected page length")
        if page["body_bytes"] > service.MESSAGE_PAGE_BODY_BYTES:
            raise AssertionError("page body budget exceeded")
    return quantiles(times)


def benchmark(sizes, samples, body_chars):
    with tempfile.TemporaryDirectory(prefix="coseat-history-") as temp:
        store = Store(temp)
        store.initialize()
        with store.transaction(write=True) as db:
            setup = service.setup_owner(db, "Synthetic Owner", "Synthetic Workspace")
            owner = service.authenticate(db, setup["token"])
            goal = service.create_goal(db, owner, setup["workspace"]["id"], "History benchmark")
        goal_id = goal["id"]
        previous = 0
        for size in sizes:
            start = time.perf_counter()
            for lo in range(previous, size, 250):
                with store.transaction(write=True) as db:
                    for i in range(lo, min(lo + 250, size)):
                        body = f"{i:08d} " + "测" * (body_chars - 9)
                        service.post_message(db, owner, goal_id, body)
            elapsed = time.perf_counter() - start
            # Choose a deep cursor once; timed requests never use OFFSET.
            with store.transaction() as db:
                middle = db.execute(
                    "SELECT event_seq FROM messages WHERE goal_id=? ORDER BY event_seq LIMIT 1 OFFSET ?",
                    (goal_id, size // 2),
                ).fetchone()[0]
                plan = db.execute(
                    "EXPLAIN QUERY PLAN SELECT body FROM messages WHERE goal_id=? AND event_seq<? "
                    "AND event_seq>0 ORDER BY event_seq DESC LIMIT ?", (goal_id, middle, 51)
                ).fetchall()
                plan_text = " ".join(row[3] for row in plan)
                if "messages_goal_seq" not in plan_text or "TEMP B-TREE" in plan_text.upper():
                    raise AssertionError(plan_text)
            measures = {mode: timed_reads(store, owner, goal_id, samples, middle, mode)
                        for mode in ("latest", "older", "after")}
            with store.transaction() as db:
                assert db.execute("SELECT COUNT(*) FROM messages WHERE goal_id=?", (goal_id,)).fetchone()[0] == size
            files = {p.name: p.stat().st_size for p in Path(temp).iterdir() if p.is_file()}
            yield {"messages": size, "body_chars": body_chars,
                   "insert_messages_per_sec": round((size - previous) / max(elapsed, 1e-9), 1),
                   "read": measures, "storage_bytes": files, "query_plan": plan_text}
            previous = size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000])
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--body-chars", type=int, default=512)
    parser.add_argument("--max-p95-ms", type=float, default=None,
                        help="Optional environment-specific gate, not a universal SLA")
    args = parser.parse_args()
    if not args.sizes or min(args.sizes) < 100 or max(args.sizes) > 1000000:
        parser.error("sizes must be between 100 and 1000000")
    if args.samples < 5 or not 10 <= args.body_chars <= 20000:
        parser.error("invalid sample count or body size")
    print(json.dumps({"benchmark": "coseat-history-domain", "python": platform.python_version(),
                      "platform": platform.platform(), "sqlite": sqlite3.sqlite_version,
                      "samples": args.samples}), flush=True)
    failed = False
    for result in benchmark(sorted(set(args.sizes)), args.samples, args.body_chars):
        print(json.dumps(result), flush=True)
        if args.max_p95_ms is not None:
            failed |= any(v["p95_ms"] > args.max_p95_ms for v in result["read"].values())
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
