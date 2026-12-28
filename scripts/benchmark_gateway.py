"""Bounded local benchmark. Default mode uses only system.time. Mixed mode uses disposable data.

The run creates audit records. Use a disposable workspace and a dedicated
agent granted only system.time. No request is automatically retried.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import statistics
import sys
import time
import uuid

import httpx

from sdk.actvern_client import ActvernClient


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return None
    index = max(0, min(len(ordered) - 1, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def one_request(token, origin, run_id, number):
    started = time.perf_counter()
    with ActvernClient(token, origin) as client:
        result = client.request("system.time", request_key=f"bench-{run_id}-{number}")
    elapsed_ms = (time.perf_counter() - started) * 1000
    if result.get("status") != "executed" or "utc" not in result.get("result", {}):
        raise ValueError("Gateway did not return an executed system.time result")
    return elapsed_ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mixed", choices=["sqlite","postgres"], help="Use temporary in-process gateways and independent worker processes")
    parser.add_argument("--requests", type=int, default=60,
                        help="number of unique harmless requests (1-100; default: 60)")
    parser.add_argument("--workers", type=int, default=4,
                        help="concurrent clients (1-20; default: 4)")
    parser.add_argument("--url", default=os.environ.get("ACTVERN_LOCAL_URL", "http://127.0.0.1:8000"))
    args = parser.parse_args()
    if not 1 <= args.requests <= 100 or not 1 <= args.workers <= 20:
        parser.error("--requests must be 1-100 and --workers must be 1-20")

    if args.mixed:
        if not 2 <= args.workers <= 4 or args.requests < 8:
            parser.error("mixed runs require 2-4 processes and 8-100 unique requests")
        import json
        from scripts.mixed_workload import run
        try:
            report = run(args.mixed, args.workers, args.requests)
        except Exception as exc:
            print("Mixed run failed:", type(exc).__name__, "Check local test database access and worker setup.", file=sys.stderr)
            return 1
        print(json.dumps(report, indent=2))
        return int(not report["passed"])

    token = os.environ.get("ACTVERN_AGENT_TOKEN", "")
    if not token:
        parser.error("Set ACTVERN_AGENT_TOKEN to a dedicated system.time-only agent token")

    try:
        with ActvernClient(token, args.url) as client:
            tools = client.tools()
        names = {tool["name"] for tool in tools.get("tools", [])}
        if tools.get("paused") or tools.get("grants") != ["system.time"] or names != {"system_time"}:
            raise ValueError("Use an unpaused disposable agent granted only system.time")

        run_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()
        latencies = []
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(one_request, token, args.url, run_id, i)
                       for i in range(args.requests)]
            for future in as_completed(futures):
                latencies.append(future.result())
        elapsed = time.perf_counter() - started
    except (ValueError, KeyError, httpx.HTTPError) as exc:
        print(f"Benchmark stopped: {exc}", file=sys.stderr)
        return 1

    print("Actvern local gateway benchmark")
    print(f"requests: {len(latencies)} | workers: {args.workers} | duration: {elapsed:.2f}s")
    print(f"throughput: {len(latencies) / elapsed:.2f} requests/s")
    print(f"latency ms: p50 {statistics.median(latencies):.1f} | "
          f"p95 {percentile(latencies, 0.95):.1f} | max {max(latencies):.1f}")
    print("scope: unique system.time requests; audit rows were created; no retries")
    print("These local measurements are not a capacity or service-level guarantee.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
