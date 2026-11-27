"""Release benchmark for Fraud Investigation Copilot seed, graph latency, and session isolation."""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
import tempfile
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from apps.api.app.main import create_app
from scripts.seed_demo import build as build_seed

QUICK_INTENTS = ("trace_flow", "shared_device", "cycle", "case_summary")


def _os_memory_mb() -> dict[str, float]:
    if sys.platform == "win32":

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_uint32),
                ("PageFaultCount", ctypes.c_uint32),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ProcessMemoryCounters),
            ctypes.c_uint32,
        ]
        psapi.GetProcessMemoryInfo.restype = ctypes.c_int

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        ok = psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
        if not ok:
            raise OSError("GetProcessMemoryInfo failed")
        return {
            "os_rss_mb": round(counters.WorkingSetSize / (1024 * 1024), 2),
            "os_peak_rss_mb": round(counters.PeakWorkingSetSize / (1024 * 1024), 2),
        }

    import resource

    ru_maxrss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = (1024 * 1024) if sys.platform == "darwin" else 1024
    peak_mb = round(ru_maxrss / divisor, 2)
    return {"os_rss_mb": peak_mb, "os_peak_rss_mb": peak_mb}


def _percentile(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    frac = rank - low
    return ordered[low] + (ordered[high] - ordered[low]) * frac


def _run_concurrent_worker(app: Any, worker_id: int) -> dict[str, Any]:
    t0 = time.perf_counter()
    client = TestClient(app)
    try:
        sess_res = client.post("/api/v1/session", json={})
        if sess_res.status_code != 200:
            raise RuntimeError(f"worker {worker_id}: session failed ({sess_res.status_code})")

        sim_res = client.post("/api/v1/simulations", json={"scenario_id": "LIVE_POLICE"})
        if sim_res.status_code != 200:
            raise RuntimeError(f"worker {worker_id}: simulation failed ({sim_res.status_code})")
        ws = sim_res.json()
        run_id = ws.get("run_id")
        if not run_id:
            raise RuntimeError(f"worker {worker_id}: missing run_id after simulation start")

        preview = ws.get("simulation_preview") or {}
        prefix = f"L{run_id}-"
        preview_nodes = preview.get("nodes", [])
        preview_edges = preview.get("edges", [])
        preview_isolated = bool(preview_nodes) and all(
            node["id"].startswith(prefix) for node in preview_nodes
        ) and all(edge["id"].startswith(prefix) for edge in preview_edges)

        target_alert = ws["alerts"][0]
        inv_payload = {
            "alert_id": target_alert["id"],
            "snapshot_revision": ws["snapshot_revision"],
            "quick_plan": {
                "intent": "trace_flow",
                "root_account_id": target_alert["root_account_id"],
                "window_hours": 24,
                "max_hops": 3,
                "include_shared_devices": True,
            },
        }
        inv_res = client.post("/api/v1/investigations", json=inv_payload)
        if inv_res.status_code == 409:
            ws = client.get("/api/v1/workspace").json()
            target_alert = ws["alerts"][0]
            inv_payload["alert_id"] = target_alert["id"]
            inv_payload["snapshot_revision"] = ws["snapshot_revision"]
            inv_payload["quick_plan"]["root_account_id"] = target_alert["root_account_id"]
            inv_res = client.post("/api/v1/investigations", json=inv_payload)

        if inv_res.status_code != 200:
            raise RuntimeError(
                f"worker {worker_id}: investigation failed ({inv_res.status_code}: {inv_res.text})"
            )
        inv = inv_res.json()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "worker_id": worker_id,
            "run_id": run_id,
            "snapshot_revision": ws["snapshot_revision"],
            "phase": ws["phase"],
            "preview_isolated": preview_isolated,
            "investigation_nodes": len(inv["result"]["graph"]["nodes"]),
            "elapsed_ms": round(elapsed_ms, 2),
        }
    finally:
        client.close()


def run_benchmark(request_count: int = 30, concurrency: int = 5) -> dict[str, Any]:
    tracemalloc.start()
    try:
        with tempfile.TemporaryDirectory(prefix="copilot-bench-") as tmpdir:
            db_path = Path(tmpdir) / "demo.sqlite"

            seed_start = time.perf_counter()
            manifest = build_seed(db_path)
            seed_build_ms = (time.perf_counter() - seed_start) * 1000.0

            startup_start = time.perf_counter()
            app = create_app(db_path)
            with TestClient(app) as client:
                startup_load_ms = (time.perf_counter() - startup_start) * 1000.0

                warm_session = client.post("/api/v1/session", json={})
                if warm_session.status_code != 200:
                    raise RuntimeError(f"warmup session failed ({warm_session.status_code})")
                ws = warm_session.json()
                rev = ws["snapshot_revision"]
                alerts = ws["alerts"]
                default_alert = ws["default_alert_id"]

                warm_case = client.get(f"/api/v1/alerts/{default_alert}", params={"snapshot_revision": rev})
                if warm_case.status_code != 200:
                    raise RuntimeError(f"warmup alert {default_alert} failed ({warm_case.status_code})")

                latencies_ms: list[float] = []
                get_count = 0
                post_count = 0
                for idx in range(request_count):
                    alert = alerts[idx % len(alerts)]
                    t_req = time.perf_counter()
                    if idx % 2 == 0:
                        res = client.get(
                            f"/api/v1/alerts/{alert['id']}",
                            params={"snapshot_revision": rev},
                        )
                        get_count += 1
                    else:
                        intent = QUICK_INTENTS[(idx // 2) % len(QUICK_INTENTS)]
                        payload = {
                            "alert_id": alert["id"],
                            "snapshot_revision": rev,
                            "quick_plan": {
                                "intent": intent,
                                "root_account_id": alert["root_account_id"],
                                "window_hours": 24,
                                "max_hops": 3,
                                "include_shared_devices": intent == "trace_flow",
                            },
                        }
                        res = client.post("/api/v1/investigations", json=payload)
                        post_count += 1
                    elapsed_ms = (time.perf_counter() - t_req) * 1000.0
                    if res.status_code != 200:
                        raise RuntimeError(
                            f"request {idx} failed ({res.status_code}: {res.text})"
                        )
                    latencies_ms.append(elapsed_ms)

                conc_start = time.perf_counter()
                with ThreadPoolExecutor(max_workers=concurrency) as pool:
                    futures = [pool.submit(_run_concurrent_worker, app, i) for i in range(concurrency)]
                    worker_results = [fut.result() for fut in futures]
                conc_wall_ms = (time.perf_counter() - conc_start) * 1000.0

                unique_run_ids = len({w["run_id"] for w in worker_results})
                unique_revisions = len({w["snapshot_revision"] for w in worker_results})
                all_isolated = (
                    unique_run_ids == concurrency
                    and unique_revisions == concurrency
                    and all(w["preview_isolated"] for w in worker_results)
                )
                if not all_isolated:
                    raise RuntimeError(
                        f"session isolation failed: unique_runs={unique_run_ids}, "
                        f"unique_revs={unique_revisions}"
                    )

        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    os_mem = _os_memory_mb()
    wall_sec = conc_wall_ms / 1000.0 if conc_wall_ms > 0 else 1e-6

    return {
        "seed": {
            "version": manifest["version"],
            "build_ms": round(seed_build_ms, 2),
            "counts": manifest["counts"],
        },
        "startup": {
            "load_ms": round(startup_load_ms, 2),
            "tracemalloc_peak_mb": round(peak_bytes / (1024 * 1024), 2),
            **os_mem,
        },
        "graph_requests": {
            "total": request_count,
            "get_alerts": get_count,
            "post_investigations": post_count,
            "p50_ms": round(_percentile(latencies_ms, 50), 2),
            "p95_ms": round(_percentile(latencies_ms, 95), 2),
            "max_ms": round(max(latencies_ms), 2),
            "mean_ms": round(sum(latencies_ms) / len(latencies_ms), 2),
        },
        "concurrency": {
            "sessions": concurrency,
            "isolated": all_isolated,
            "unique_run_ids": unique_run_ids,
            "unique_revisions": unique_revisions,
            "wall_ms": round(conc_wall_ms, 2),
            "sessions_per_sec": round(concurrency / wall_sec, 2),
            "requests_per_sec": round((concurrency * 3) / wall_sec, 2),
            "workers": worker_results,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to write JSON report.")
    parser.add_argument("--requests", type=int, default=30, help="Number of timed graph requests.")
    parser.add_argument("--concurrency", type=int, default=5, help="Number of concurrent isolated sessions.")
    args = parser.parse_args()

    report = run_benchmark(request_count=args.requests, concurrency=args.concurrency)
    formatted = json.dumps(report, indent=2)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(formatted + "\n", encoding="utf-8")
    print(formatted)


if __name__ == "__main__":
    main()
