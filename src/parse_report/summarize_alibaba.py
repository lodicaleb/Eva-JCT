"""
Summarize simulation results in the format of the Eva paper's Tables 13/14:

    Total Cost (Norm. Cost) | Num. of Tasks per Instance | Norm. Job Tput | JCT (h) | Job Idle Time (h)

Metric definitions used here:
  * Total cost        : "Total cost: ..." line printed by the simulator at the end of the run
                        (instance-seconds x hourly price, the number the paper reports).
  * Norm. cost        : total cost / No-Packing total cost.
  * Tasks per instance: sampled every 300 s; at each sample the number of tasks on
                        running instances divided by the number of running instances,
                        averaged over all samples with at least one running instance.
  * Norm. job tput    : mean over jobs of (average observed throughput / full throughput).
  * JCT               : mean of (end time - arrival time) over finished jobs, in hours.
  * Job idle time     : mean over finished jobs of JCT minus execution time, i.e. time spent
                        waiting for the next scheduling round plus launch / migration delays
                        (Table 1), in hours.

Usage (from src/):
    python parse_report/summarize_alibaba.py simulation_experiments/alibaba
"""
import argparse
import bisect
import gzip
import json
import os
import re
import sys

import numpy as np

SCHEDULER_LABELS = {
    "NaiveScheduler": "No-Packing",
    "EVAGangScheduler": "Eva",
    "EVAJCTScheduler": "Eva-JCT",
}

COST_RE = re.compile(r"Total cost: ([\d.]+)")


def read_total_cost(log_path):
    with open(log_path) as f:
        for line in f:
            m = COST_RE.search(line)
            if m:
                return float(m.group(1))
    return None


def tasks_per_instance(report, step=300):
    max_t = 0
    per_instance = []
    for inst in report["instances"].values():
        hist = sorted(((h["timestamp"], len(h["task_ids"])) for h in inst["history"]), key=lambda x: x[0])
        times = [h[0] for h in hist]
        counts = [h[1] for h in hist]
        sessions = []
        for s in inst["active_session_queue"]:
            start = s.get("worker_register_start_time")
            end = s.get("shut_down_start_time")
            if start is None:
                continue
            sessions.append((start, end))
            max_t = max(max_t, end or 0, start)
        per_instance.append((times, counts, sessions))

    n_samples = int(max_t // step) + 1
    tasks = np.zeros(n_samples)
    insts = np.zeros(n_samples)
    for times, counts, sessions in per_instance:
        for start, end in sessions:
            end = max_t if end is None else end
            first = int(np.ceil(start / step))
            last = int(end // step)
            for k in range(first, last + 1):
                t = k * step
                idx = bisect.bisect_right(times, t) - 1
                insts[k] += 1
                tasks[k] += counts[idx] if idx >= 0 else 0
    mask = insts > 0
    return float(np.mean(tasks[mask] / insts[mask])) if mask.any() else float("nan")


def _open_report(report_path):
    if not os.path.exists(report_path) and os.path.exists(report_path + ".gz"):
        return gzip.open(report_path + ".gz", "rt")
    return open(report_path)


def summarize(report_path, log_path):
    with _open_report(report_path) as f:
        report = json.load(f)

    jct, idle = [], []
    for job in report["jobs"].values():
        if not job["history"] or job["history"][-1]["status"] != "FINISHED":
            continue
        jct.append(job["end_timestamp"] - job["arrival_time"])
        # execution time as in parse_report/utils.get_execution_time
        exec_time, prev_start = 0, None
        for s in job["execution_session_queue"]:
            if prev_start is not None:
                exec_time += s["migrating_start_time"] - prev_start
            prev_start = s["execution_start_time"]
        if prev_start is not None:
            exec_time += job["end_timestamp"] - prev_start
        idle.append((job["end_timestamp"] - job["arrival_time"]) - exec_time)

    tput = []
    for task in report["tasks"].values():
        if task.get("full_throughput") and task.get("observed_throughputs"):
            tput.append(task["average_observed_throughput"] / task["full_throughput"])

    migrations = sum(max(0, len(j["execution_session_queue"]) - 1) for j in report["jobs"].values())

    return {
        "cost": read_total_cost(log_path),
        "tasks_per_instance": tasks_per_instance(report),
        "norm_tput": float(np.mean(tput)) if tput else float("nan"),
        "jct_h": float(np.mean(jct)) / 3600 if jct else float("nan"),
        "idle_h": float(np.mean(idle)) / 3600 if idle else float("nan"),
        "finished_jobs": len(jct),
        "total_jobs": len(report["jobs"]),
        "instances_launched": len(report["instances"]),
        "migrations_per_job": migrations / max(1, len(report["jobs"])),
    }


def parse_alpha(text):
    """Read an alpha value; fractions are allowed, e.g. "0.5", "1/3", "2/3"."""
    from fractions import Fraction
    a = float(Fraction(text))
    if not 0 <= a < 1:
        raise ValueError(f"alpha must be in [0, 1), got {text}")
    return a


def alpha_tag(a):
    """Folder tag for an alpha value, e.g. alpha0.5, alpha0.3333."""
    return f"alpha{a:.4g}"


def alpha_label(a):
    """Label for tables, e.g. alpha=0.33."""
    return "α=" + f"{a:.2f}".rstrip("0").rstrip(".")


def tag_to_alpha(tag):
    """alpha from a folder tag; older folders were named with w = alpha / (1 - alpha) (betaW)."""
    if tag.startswith("alpha"):
        return float(tag[len("alpha"):])
    if tag.startswith("beta"):
        w = float(tag[len("beta"):])
        return w / (1 + w)
    return None


def find_runs(results_dir):
    runs = {}
    for name in sorted(os.listdir(results_dir)):
        d = os.path.join(results_dir, name)
        sched, _, tag = name.split("_")[0].partition("-")  # e.g. EVAJCTScheduler-alpha0.5_pai_200
        rp = os.path.join(d, "report.json")
        if sched in SCHEDULER_LABELS and (os.path.isfile(rp) or os.path.isfile(rp + ".gz")):
            a = tag_to_alpha(tag) if tag else None
            label = SCHEDULER_LABELS[sched] + (f" {alpha_label(a)}" if a is not None else "")
            runs[label] = d
    return runs


def print_table(results):
    order = [s for s in ["No-Packing", "Eva"] if s in results]
    order += sorted((s for s in results if s not in order),
                    key=lambda s: (s.split(" ")[0], float(s.split("=")[1]) if "=" in s else 0.0))
    base = results.get("No-Packing", {}).get("cost")
    hdr = f"{'Scheduler':<14}{'Total cost ($)':>16}{'Norm.':>8}{'Tasks/inst':>12}{'Norm.tput':>11}{'JCT (h)':>9}{'Idle (h)':>10}{'Finished':>12}"
    print(hdr)
    print("-" * len(hdr))
    for s in order:
        r = results[s]
        norm = f"{100 * r['cost'] / base:.0f}%" if base and r["cost"] else "-"
        cost = f"{r['cost']:,.0f}" if r["cost"] else "n/a"
        print(f"{s:<14}{cost:>16}{norm:>8}{r['tasks_per_instance']:>12.2f}{r['norm_tput']:>11.2f}"
              f"{r['jct_h']:>9.2f}{r['idle_h']:>10.2f}{r['finished_jobs']:>7}/{r['total_jobs']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("results_dir", help="directory containing <Scheduler>_<trace>/ run folders")
    parser.add_argument("--json-out", default=None, help="also write the summary to this JSON file")
    args = parser.parse_args()

    runs = find_runs(args.results_dir)
    if not runs:
        sys.exit(f"No finished runs found in {args.results_dir}")
    results = {s: summarize(os.path.join(d, "report.json"), os.path.join(d, "log.txt")) for s, d in runs.items()}
    print_table(results)
    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(results, f, indent=2)


if __name__ == "__main__":
    main()
