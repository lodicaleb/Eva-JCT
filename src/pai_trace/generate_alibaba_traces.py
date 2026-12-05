"""
Generate the 6,274-job Alibaba (cluster-trace-gpu-v2023 / openb) simulation traces
used in Section 6.3 of the Eva paper (EuroSys '25).

Two traces share the same jobs, resource demands, arrival times and workload mapping;
they differ only in job duration (paper Table 9):

  * traces/pai_full.json          -> Gavel-style durations    (paper Table 14)
  * traces/pai_full_alibaba.json  -> original Alibaba durations (paper Table 13)

It also writes traces/pai_200_alibaba.json: 200 jobs sampled at random (seed 3) from
the pod list, with Alibaba durations. The first 200 jobs of pai_full_alibaba.json are
not used for this, because they include a few pods that run for months (mean duration
214 h instead of 9.1 h), which makes a "small" simulation take hours. The sample is the
same as the seed-3 Alibaba trace of run_seed_study.py.

The repository only ships pai_full.json. This script regenerates it byte-for-byte
(seed=3, no shuffling, 20-minute mean Poisson inter-arrival) as a sanity check, and
then produces the Alibaba-duration variant with `use_pai_duration=True`.

Usage (from src/):
    python pai_trace/generate_alibaba_traces.py
"""
import argparse
import contextlib
import random
import io
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from trace_generator import read_pai_jobs, TraceGenerator  # noqa: E402

SEED = 3                  # seed that reproduces the shipped pai_full.json exactly
AVAIL_TIME_LAMBDA = 1200  # mean inter-arrival time of 20 minutes (paper Sec. 6.1)


def build_trace(use_pai_duration, n_jobs=None):
    jobs = read_pai_jobs(
        os.path.join(HERE, "openb_pod_list_default.csv"),
        os.path.join(HERE, "..", "simulation", "config", "ec2_config_virt.json"),
    )
    if n_jobs is not None:  # random sample, as in run_seed_study.py
        idx = sorted(random.Random(SEED).sample(range(len(jobs)), n_jobs))
        jobs = [jobs[i] for i in idx]
    with contextlib.redirect_stdout(io.StringIO()):  # generator is very chatty
        trace = TraceGenerator(
            pai_jobs=jobs,
            ending_job_id=29,
            avail_time_lambda=AVAIL_TIME_LAMBDA,
            workload_catalog_path=os.path.join(HERE, "..", "workloads", "workload_catalog.json"),
            random_migration_time=False,
            seed=SEED,
            use_pai_duration=use_pai_duration,
        ).generate()
    # round-trip through JSON so keys are strings, like the files on disk
    return len(jobs), json.loads(json.dumps(trace))


def describe(name, trace):
    d = np.array([j["duration"] for j in trace.values()]) / 3600
    print(f"{name}: {len(trace)} jobs | duration (h) mean {d.mean():.1f}, "
          f"median {np.median(d):.1f}, P80 {np.percentile(d, 80):.1f}, P95 {np.percentile(d, 95):.1f}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=os.path.join(HERE, "traces", "pai_full_alibaba.json"))
    parser.add_argument("--skip-check", action="store_true",
                        help="do not verify that pai_full.json is reproduced exactly")
    args = parser.parse_args()

    if not args.skip_check:
        n, gavel = build_trace(use_pai_duration=False)
        shipped_path = os.path.join(HERE, "traces", "pai_full.json")
        with open(shipped_path) as f:
            shipped = json.load(f)
        print(f"Jobs after filtering failed / unplaceable pods: {n} (paper: 6,274)")
        print(f"Regenerated Gavel trace identical to shipped pai_full.json: {gavel == shipped}")
        describe("Gavel   (paper Table 9: 16.7 / 4.5 / 16.4 / 96.6)", gavel)

    _, alibaba = build_trace(use_pai_duration=True)
    describe("Alibaba (paper Table 9:  9.1 / 0.2 /  1.0 /  5.2)", alibaba)
    with open(args.out, "w") as f:
        json.dump(alibaba, f, indent=4)
    print(f"Wrote {args.out}")

    # 200 jobs sampled with seed 3, Alibaba durations
    _, small = build_trace(use_pai_duration=True, n_jobs=200)
    small_path = os.path.join(os.path.dirname(args.out), "pai_200_alibaba.json")
    with open(small_path, "w") as f:
        json.dump(small, f, indent=4)
    describe("Alibaba, 200 sampled jobs", small)
    print(f"Wrote {small_path}")


if __name__ == "__main__":
    main()
