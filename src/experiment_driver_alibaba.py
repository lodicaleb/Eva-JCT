"""
Run the Alibaba production-trace simulation (6,274 jobs) of the Eva paper and our
extension Eva-JCT, then print a summary table.

Three schedulers are available: No-Packing (NaiveScheduler), Eva (EVAGangScheduler)
and Eva-JCT (EVAJCTScheduler, one run per value of --alphas, the weight of JCT in
the objective, 0 <= alpha < 1; fractions such as 1/3 are accepted).
Runs that already have a finished result are skipped.

Traces (--durations):
    small_alibaba   first 200 jobs, Alibaba durations  (pai_200_alibaba.json)
    small           first 200 jobs, Gavel durations    (pai_200.json)
    alibaba         6,274 jobs, Alibaba durations      (pai_full_alibaba.json, default)
    gavel           6,274 jobs, Gavel durations        (pai_full.json)

Examples (run from src/):
    # 200 jobs, Alibaba durations (several hours: a few jobs run for months)
    python experiment_driver_alibaba.py --durations small_alibaba --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --alphas 0 1/3 0.5 2/3 0.8 0.9 0.99

    # main experiment: Alibaba durations, No-Packing, Eva and Eva-JCT with alpha = 0.5
    python experiment_driver_alibaba.py --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --alphas 0.5

    # sensitivity to alpha (No-Packing / Eva results are reused)
    python experiment_driver_alibaba.py --schedulers EVAJCTScheduler --alphas 1/3 0.5 2/3 0.8

    # Gavel job durations (the trace shipped as pai_full.json)
    python experiment_driver_alibaba.py --durations gavel --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler

    # only re-print the table from finished runs
    python experiment_driver_alibaba.py --summary-only
"""
import argparse
import json
import os
import random
import subprocess
import sys
import time

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(SRC_DIR)  # all config paths below are relative to src/
sys.path.insert(0, SRC_DIR)

from experiment_driver_full import generate_config  # noqa: E402  (same settings as the authors' driver)
from parse_report import summarize_alibaba  # noqa: E402

TRACES = {
    "alibaba": "pai_trace/traces/pai_full_alibaba.json",  # paper Table 13
    "gavel": "pai_trace/traces/pai_full.json",            # paper Table 14
    "small": "pai_trace/traces/pai_200.json",             # first 200 jobs, Gavel durations
    "small_alibaba": "pai_trace/traces/pai_200_alibaba.json",  # first 200 jobs, Alibaba durations
}
ALL_SCHEDULERS = [
    "NaiveScheduler",    # No-Packing baseline (master/scheduler/naive_scheduler.py)
    "EVAGangScheduler",  # Eva (master/scheduler/eva_gang_scheduler.py)
    "EVAJCTScheduler",   # Eva-JCT: Eva + JCT in the objective (master/scheduler/eva_jct_scheduler.py)
]
DEFAULT_SCHEDULERS = ["NaiveScheduler", "EVAGangScheduler"]
PORT_NAMES = ["simulator_port", "event_receiver_port", "eva_port", "master_port", "worker_port"]


def _startup_failed(wd):
    """True if a run died at startup because one component could not reach another (timing race)."""
    try:
        with open(os.path.join(wd, "log.txt")) as f:
            text = f.read()
    except OSError:
        return False
    return "Total cost:" not in text and "failed to connect to all addresses" in text


def port_is_free(port):
    """True if nothing is listening on / bound to this local port."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def ensure_trace(durations):
    path = TRACES[durations]
    if not os.path.exists(path):
        if durations not in ("alibaba", "small_alibaba"):
            sys.exit(f"Trace {path} not found")
        print(f"{path} not found, generating it ...")
        subprocess.run([sys.executable, "pai_trace/generate_alibaba_traces.py", "--skip-check"], check=True)
    return path


def launch(scheduler, trace_file, working_dir, ports, scheduler_args, extra_args=None):
    os.makedirs(working_dir, exist_ok=True)
    config = generate_config(scheduler, trace_file, os.path.join(working_dir, "report.json"), ports)
    config["scheduler"]["args"].update(scheduler_args.get(scheduler, {}))
    config["scheduler"]["args"].update(extra_args or {})
    config_file = os.path.join(working_dir, "config.json")
    with open(config_file, "w") as f:
        json.dump(config, f, indent=2)
    log = open(os.path.join(working_dir, "log.txt"), "w")
    proc = subprocess.Popen(
        [sys.executable, "eva_simulate.py", "--config-path", config_file, "--logging"],
        stdout=log, stderr=subprocess.STDOUT,
    )
    return proc, log


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--durations", choices=list(TRACES), default="alibaba",
                        help="trace: alibaba or gavel (6,274 jobs), small_alibaba or small (first 200 jobs)")
    parser.add_argument("--schedulers", nargs="+", default=DEFAULT_SCHEDULERS,
                        help=f"default: {' '.join(DEFAULT_SCHEDULERS)}; all: {' '.join(ALL_SCHEDULERS)}")
    parser.add_argument("--rerun", action="store_true",
                        help="run a scheduler again even if a finished result already exists")
    parser.add_argument("--parallel", type=int, default=2,
                        help="number of simulations to run at the same time (each uses ~1 CPU core)")
    parser.add_argument("--out-dir", default=None,
                        help="results directory (default: simulation_experiments/<durations>)")
    parser.add_argument("--scheduler-args", default="{}",
                        help='JSON dict of extra constructor args per scheduler, e.g. \'{"EVAGangScheduler": {"x": 1}}\'')
    parser.add_argument("--alphas", nargs="+", type=summarize_alibaba.parse_alpha, default=[0.5],
                        help="alpha values (weight of JCT, 0 <= alpha < 1) to run for EVAJCTScheduler, "
                             "one run per value, e.g. --alphas 1/3 0.5 2/3 0.8")
    parser.add_argument("--summary-only", action="store_true", help="skip simulation, only print the summary")
    args = parser.parse_args()

    out_dir = args.out_dir or os.path.join("simulation_experiments", args.durations)
    trace_file = ensure_trace(args.durations)
    trace_name = os.path.splitext(os.path.basename(trace_file))[0]

    if not args.summary_only:
        scheduler_args = json.loads(args.scheduler_args)
        used_ports = set()
        # one run per (scheduler, tag, extra constructor args)
        runs = []
        for sched in args.schedulers:
            if sched == "EVAJCTScheduler":
                runs += [(sched, summarize_alibaba.alpha_tag(a), {"alpha": a}) for a in args.alphas]
            else:
                runs.append((sched, "", {}))
        pending = []
        for sched, tag, extra in runs:
            name = f"{sched}-{tag}" if tag else sched
            wd_new = os.path.join(out_dir, f"{name}_{trace_name}")
            if "alpha" in extra and not os.path.exists(wd_new):
                # results from older versions were stored as betaW with W = alpha / (1 - alpha)
                w = round(extra["alpha"] / (1 - extra["alpha"]), 6)
                wd_old = os.path.join(out_dir, f"{sched}-beta{w:g}_{trace_name}")
                if os.path.isdir(wd_old):
                    os.rename(wd_old, wd_new)
                    print(f"Renamed {wd_old} -> {wd_new}")
            log = os.path.join(wd_new, "log.txt")
            if not args.rerun and os.path.exists(log) and summarize_alibaba.read_total_cost(log) is not None:
                print(f"Skipping {name}: finished result already in {os.path.dirname(log)} (use --rerun to redo)")
            else:
                pending.append((sched, name, extra))
        running = {}
        retries = {}
        t0 = time.time()
        while pending or running:
            while pending and len(running) < args.parallel:
                sched, name, extra = pending.pop(0)
                ports = {}
                for port_name in PORT_NAMES:
                    p = None
                    while p is None or p in used_ports or not port_is_free(p):
                        p = random.randint(20000, 25000)
                    used_ports.add(p)
                    ports[port_name] = p
                wd = os.path.join(out_dir, f"{name}_{trace_name}")
                running[name] = (*launch(sched, trace_file, wd, ports, scheduler_args, extra), time.time(), wd)
                print(f"[{time.strftime('%H:%M:%S')}] started  {name} -> {wd}", flush=True)
            time.sleep(5)
            for name, (proc, log, started, wd) in list(running.items()):
                if proc.poll() is not None:
                    log.close()
                    cost = summarize_alibaba.read_total_cost(os.path.join(wd, "log.txt"))
                    if cost is None and _startup_failed(wd) and retries.get(name, 0) < 2:
                        retries[name] = retries.get(name, 0) + 1
                        sched = next(r[0] for r in runs if (f"{r[0]}-{r[1]}" if r[1] else r[0]) == name)
                        extra = next(r[2] for r in runs if (f"{r[0]}-{r[1]}" if r[1] else r[0]) == name)
                        pending.insert(0, (sched, name, extra))
                        del running[name]
                        print(f"[{time.strftime('%H:%M:%S')}] startup race in {name}, retrying ({retries[name]}/2)", flush=True)
                        continue
                    status = f"total cost ${cost:,.0f}" if cost is not None else f"FAILED (exit {proc.returncode}, see {wd}/log.txt)"
                    print(f"[{time.strftime('%H:%M:%S')}] finished {name} in {(time.time() - started) / 60:.1f} min: {status}", flush=True)
                    del running[name]
        print(f"All simulations done in {(time.time() - t0) / 60:.1f} min\n")

    runs = summarize_alibaba.find_runs(out_dir)
    results = {s: summarize_alibaba.summarize(os.path.join(d, "report.json"), os.path.join(d, "log.txt"))
               for s, d in runs.items()}
    summarize_alibaba.print_table(results)
    with open(os.path.join(out_dir, "summary.json"), "w") as f:
        json.dump(results, f, indent=2)


if __name__ == "__main__":
    main()
