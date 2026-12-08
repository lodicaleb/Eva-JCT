"""
Repeated-trace study: is the improvement over Eva consistent?

For each seed, a different trace is generated (a different random
sample of jobs from the Alibaba pod list, different Poisson arrival times and a
different job-to-workload mapping, same generator settings as the paper's trace).
Every configuration below is run on every trace:

    No-Packing        NaiveScheduler
    Eva               EVAGangScheduler
    Eva-JCT           EVAJCTScheduler,   alpha = --alpha

Costs and JCTs are normalized by No-Packing on the same trace, and every variant is
compared to Eva on the same trace (paired comparison).

Examples (from src/):
    python run_seed_study.py                          # 200 jobs, Alibaba durations, seeds 3 4 5, alpha 0.5
    python run_seed_study.py --durations gavel        # same with Gavel durations (like pai_200.json)
    python run_seed_study.py --seeds 3 4 5 6 7        # more traces
    python run_seed_study.py --n-jobs 6274 --seeds 3  # seed 3 with all jobs = pai_full_alibaba.json
    python run_seed_study.py --alpha-sweep 0.2 1/3 0.5 2/3 0.8   # which alpha gives the best trade-off?
    python run_seed_study.py --summary-only           # re-print the tables
"""
import argparse
import contextlib
import io
import json
import os
import random
import sys
import time

import numpy as np

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(SRC_DIR)
sys.path.insert(0, SRC_DIR)
sys.path.insert(0, os.path.join(SRC_DIR, "pai_trace"))

from experiment_driver_alibaba import launch, PORT_NAMES, port_is_free  # noqa: E402
from parse_report import summarize_alibaba  # noqa: E402


def configs(alpha, alpha_sweep=None):
    if alpha_sweep:  # No-Packing, Eva and Eva-JCT for every alpha
        return [("No-Packing", "NaiveScheduler", {}), ("Eva", "EVAGangScheduler", {})] + \
               [(f"Eva-JCT {summarize_alibaba.alpha_label(a)}", "EVAJCTScheduler", {"alpha": a}) for a in alpha_sweep]
    return [
        ("No-Packing", "NaiveScheduler", {}),
        ("Eva", "EVAGangScheduler", {}),
        ("Eva-JCT", "EVAJCTScheduler", {"alpha": alpha}),
    ]


def make_trace(n_jobs, seed, out_path, durations="alibaba"):
    """n_jobs sampled from the filtered pod list with Random(seed); Alibaba or Gavel durations."""
    from trace_generator import read_pai_jobs, TraceGenerator
    jobs = read_pai_jobs("pai_trace/openb_pod_list_default.csv", "simulation/config/ec2_config_virt.json")
    if n_jobs < len(jobs):
        idx = sorted(random.Random(seed).sample(range(len(jobs)), n_jobs))
        jobs = [jobs[i] for i in idx]
    with contextlib.redirect_stdout(io.StringIO()):
        trace = TraceGenerator(pai_jobs=jobs, ending_job_id=29, avail_time_lambda=1200,
                               workload_catalog_path="workloads/workload_catalog.json",
                               random_migration_time=False, seed=seed,
                               use_pai_duration=(durations == "alibaba")).generate()
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(trace, f, indent=2)
    d = np.array([j["duration"] for j in trace.values()]) / 3600
    print(f"  {out_path}: {len(trace)} jobs, duration mean {d.mean():.1f} h, median {np.median(d):.2f} h")


def startup_failed(wd):
    """True if a run died at startup because one component could not reach another (timing race)."""
    try:
        with open(os.path.join(wd, "log.txt")) as f:
            text = f.read()
    except OSError:
        return False
    return "Total cost:" not in text and "failed to connect to all addresses" in text


def run_all(specs, parallel, max_retries=2):
    used_ports, pending, running = set(), list(specs), {}
    retries = {}
    t0 = time.time()
    while pending or running:
        while pending and len(running) < parallel:
            name, sched, extra, trace, wd = pending.pop(0)
            ports = {}
            for p_name in PORT_NAMES:
                p = None
                while p is None or p in used_ports or not port_is_free(p):
                    p = random.randint(20000, 25000)
                used_ports.add(p)
                ports[p_name] = p
            running[wd] = (name, *launch(sched, trace, wd, ports, {}, extra), time.time())
            print(f"[{time.strftime('%H:%M:%S')}] started  {wd}", flush=True)
        time.sleep(3)
        for wd, (name, proc, log, started) in list(running.items()):
            if proc.poll() is not None:
                log.close()
                del running[wd]
                cost = summarize_alibaba.read_total_cost(os.path.join(wd, "log.txt"))
                if cost is None and startup_failed(wd) and retries.get(wd, 0) < max_retries:
                    retries[wd] = retries.get(wd, 0) + 1
                    spec = next(sp for sp in specs if sp[4] == wd)
                    pending.insert(0, spec)
                    print(f"[{time.strftime('%H:%M:%S')}] startup race in {wd}, retrying ({retries[wd]}/{max_retries})", flush=True)
                    continue
                status = f"${cost:,.0f}" if cost is not None else f"FAILED (see {wd}/log.txt)"
                print(f"[{time.strftime('%H:%M:%S')}] finished {wd} in {(time.time() - started) / 60:.1f} min: {status}", flush=True)
    print(f"All runs done in {(time.time() - t0) / 60:.1f} min\n")


def fmt(vals, pct=False, digits=2):
    vals = np.array(vals, dtype=float)
    if pct:
        return f"{100 * vals.mean():6.1f}% ± {100 * vals.std(ddof=1) if len(vals) > 1 else 0:4.1f}"
    return f"{vals.mean():6.{digits}f} ± {vals.std(ddof=1) if len(vals) > 1 else 0:.{digits}f}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n-jobs", type=int, default=200)
    ap.add_argument("--durations", choices=["alibaba", "gavel"], default="alibaba",
                    help="job-duration model (paper Table 13 = alibaba, Table 14 = gavel)")
    ap.add_argument("--seeds", type=int, nargs="+", default=[3, 4, 5])
    ap.add_argument("--alpha", type=summarize_alibaba.parse_alpha, default=0.5,
                    help="weight of JCT for Eva-JCT, 0 <= alpha < 1 (fractions such as 1/3 are accepted)")
    ap.add_argument("--alpha-sweep", type=summarize_alibaba.parse_alpha, nargs="+", default=None,
                    help="run No-Packing, Eva and Eva-JCT for each of these alpha values")
    ap.add_argument("--parallel", type=int, default=2)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--rerun", action="store_true")
    ap.add_argument("--summary-only", action="store_true")
    args = ap.parse_args()

    out_dir = args.out_dir or os.path.join("simulation_experiments", f"seed_study_{args.durations}_n{args.n_jobs}")
    cfgs = configs(args.alpha, args.alpha_sweep)
    traces = {s: os.path.join("pai_trace", "traces", "seeds", f"pai_{args.durations}_n{args.n_jobs}_s{s}.json") for s in args.seeds}

    def wd_of(seed, name):
        if name.startswith("Eva-JCT α="):
            a = next(e["alpha"] for n, _, e in cfgs if n == name)
            return os.path.join(out_dir, f"seed{seed}", f"Eva-JCT_{summarize_alibaba.alpha_tag(a)}")
        tag = name if name in ("No-Packing", "Eva") else f"{name}_{summarize_alibaba.alpha_tag(args.alpha)}"
        return os.path.join(out_dir, f"seed{seed}", tag)

    if not args.summary_only:
        print("Traces:")
        for s, path in traces.items():
            if not os.path.exists(path):
                make_trace(args.n_jobs, s, path, args.durations)
            else:
                print(f"  {path} (exists)")
        specs = []
        for s in args.seeds:
            for name, sched, extra in cfgs:
                wd = wd_of(s, name)
                log = os.path.join(wd, "log.txt")
                if not args.rerun and os.path.exists(log) and summarize_alibaba.read_total_cost(log) is not None:
                    continue
                specs.append((name, sched, extra, traces[s], wd))
        print(f"{len(specs)} simulations to run ({args.parallel} at a time)")
        run_all(specs, args.parallel)

    # ---------------- collect ----------------
    res = {}  # name -> seed -> metrics
    for s in args.seeds:
        for name, _, _ in cfgs:
            wd = wd_of(s, name)
            if os.path.exists(os.path.join(wd, "report.json")) and \
                    summarize_alibaba.read_total_cost(os.path.join(wd, "log.txt")) is not None:
                res.setdefault(name, {})[s] = summarize_alibaba.summarize(
                    os.path.join(wd, "report.json"), os.path.join(wd, "log.txt"))
    seeds = [s for s in args.seeds if all(s in res.get(n, {}) for n, _, _ in cfgs)]
    if not seeds:
        sys.exit("No seed has results for every configuration yet.")

    base = {s: res["No-Packing"][s] for s in seeds}
    alpha_txt = "alpha sweep" if args.alpha_sweep else summarize_alibaba.alpha_label(args.alpha)
    print(f"{args.durations.capitalize()} durations, {args.n_jobs} jobs, seeds {seeds}, {alpha_txt}  (mean ± std over seeds)\n")
    hdr = f"{'Config':<15}{'Norm. cost':>17}{'Norm. JCT':>17}{'JCT (h)':>16}{'Norm. tput':>15}{'Tasks/inst':>15}{'Idle (h)':>15}"
    print(hdr)
    print("-" * len(hdr))
    summary = {}
    for name, _, _ in cfgs:
        nc = [res[name][s]["cost"] / base[s]["cost"] for s in seeds]
        nj = [res[name][s]["jct_h"] / base[s]["jct_h"] for s in seeds]
        row = {
            "norm_cost": nc, "norm_jct": nj,
            "jct_h": [res[name][s]["jct_h"] for s in seeds],
            "norm_tput": [res[name][s]["norm_tput"] for s in seeds],
            "tasks_per_instance": [res[name][s]["tasks_per_instance"] for s in seeds],
            "idle_h": [res[name][s]["idle_h"] for s in seeds],
            "cost": [res[name][s]["cost"] for s in seeds],
        }
        summary[name] = row
        print(f"{name:<15}{fmt(nc, pct=True):>17}{fmt(nj, pct=True):>17}{fmt(row['jct_h']):>16}"
              f"{fmt(row['norm_tput']):>15}{fmt(row['tasks_per_instance']):>15}{fmt(row['idle_h']):>15}")

    print("\nPer-seed normalized cost (cost / No-Packing on the same trace):")
    print(f"{'Config':<15}" + "".join(f"{'seed ' + str(s):>11}" for s in seeds))
    for name, _, _ in cfgs:
        print(f"{name:<15}" + "".join(f"{100 * v:>10.1f}%" for v in summary[name]["norm_cost"]))

    print("\nPaired comparison with Eva on the same trace:")
    print(f"{'Config':<15}{'cost vs Eva':>16}{'better on':>12}{'JCT vs Eva':>16}{'better on':>12}")
    for name, _, _ in cfgs:
        if name in ("No-Packing", "Eva"):
            continue
        dc = [res[name][s]["cost"] / res["Eva"][s]["cost"] - 1 for s in seeds]
        dj = [res[name][s]["jct_h"] / res["Eva"][s]["jct_h"] - 1 for s in seeds]
        print(f"{name:<15}{fmt(dc, pct=True):>16}{f'{sum(d < 0 for d in dc)}/{len(seeds)}':>12}"
              f"{fmt(dj, pct=True):>16}{f'{sum(d < 0 for d in dj)}/{len(seeds)}':>12}")
        summary[name]["cost_vs_eva"] = dc
        summary[name]["jct_vs_eva"] = dj

    summary_file = os.path.join(out_dir, "summary_alpha_sweep.json" if args.alpha_sweep else "summary.json")
    with open(summary_file, "w") as f:
        json.dump({"n_jobs": args.n_jobs, "seeds": seeds, "alpha": args.alpha, "results": summary}, f, indent=2)
    print(f"\nWrote {summary_file}")


if __name__ == "__main__":
    main()
