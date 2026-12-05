# Eva-JCT: Balancing Cost and Job Completion Time in Cloud-Based Cluster Scheduling

This repository contains the code, traces, and results of our course project at
Carleton University (Cloud and Data Center Networking):

1. **Reproduction** of the Alibaba production-trace simulation (6,274 jobs) of
   *Eva: Cost-Efficient Cloud-Based Cluster Scheduling* (Chang and Venkataraman,
   EuroSys 2025).
2. **Eva-JCT**, an extension of Eva that puts job completion time (JCT) in the
   scheduling objective, which the Eva paper leaves as future work.

It is built on the official Eva artifact,
[uw-mad-dash/Eva](https://github.com/uw-mad-dash/Eva) (Apache 2.0). We kept only
the files needed to run the simulation and added our own files, which are
marked with ★ below.

**Authors:** Caleb Ludinga Lodi and Oluwakolade Ejiwunmi, School of Information
Technology, Carleton University.

---

## Contents

- [Main results](#main-results)
- [What Eva-JCT changes](#what-eva-jct-changes)
- [Installation](#installation)
- [Running the experiments](#running-the-experiments)
- [How a simulation works](#how-a-simulation-works)
- [Repository structure and role of each file](#repository-structure-and-role-of-each-file)
- [Outputs and metrics](#outputs-and-metrics)
- [Files removed from the original artifact](#files-removed-from-the-original-artifact)
- [Citation and license](#citation-and-license)

---

## Main results

Full Alibaba trace (6,274 jobs, Alibaba job durations), from
`src/simulation_experiments/alibaba/summary.json`:

| Scheduler | Total cost | Norm. cost | Mean JCT | JCT vs No-Packing | Tasks / instance | Migrations / job |
|---|---:|---:|---:|---:|---:|---:|
| No-Packing | $442,334 | 100.0% | 9.18 h | — | 0.99 | 0.00 |
| Eva | $279,410 | 63.2% | 10.93 h | +19.1% | 2.44 | 3.88 |
| Eva-JCT, α = 1/3 | $280,270 | 63.4% | 10.07 h | +9.7% | 1.99 | 1.30 |
| **Eva-JCT, α = 0.5** | **$273,761** | **61.9%** | **9.82 h** | **+7.0%** | 1.86 | 0.96 |
| Eva-JCT, α = 2/3 | $275,940 | 62.4% | 9.60 h | +4.6% | 1.51 | 0.99 |
| Eva-JCT, α = 0.8 | $299,286 | 67.7% | 9.42 h | +2.6% | 1.24 | 0.38 |

With α = 0.5, Eva-JCT is **2.0% cheaper** than Eva and its mean JCT is **10.2%
lower**. Most of the gain comes from fewer reconfigurations: migrations per job
drop from 3.88 to 0.96. On six additional 200-job traces (three with Alibaba
durations and three with Gavel durations), Eva-JCT has a lower JCT than Eva on
6 of 6 traces and a lower cost on 5 of 6
(`src/simulation_experiments/seed_study_results_cloud/`).

Our No-Packing cost ($442K) is lower than the value reported in the Eva paper
($480K), most likely because of a different instance-price configuration. All
comparisons in this repository use the same configuration for every scheduler.

---

## What Eva-JCT changes

Eva minimizes the total provisioning cost, Σ cᵢ·tᵢ, over instances i. Eva-JCT
minimizes a weighted sum of cost and job delay:

```
min (1 − α) · Σ cᵢ·tᵢ  +  α · Σ pⱼ·Δⱼ          α ∈ [0, 1)
```

where Δⱼ is the delay added to job j by co-location slowdowns and migrations,
and pⱼ is the job's reservation price. In the code this means three changes,
all in `src/master/scheduler/eva_jct_scheduler.py`:

1. **JCT-aware reservation price.** A task's value on an instance is
   RP·(tput − α) / (1 − α), so slowdowns from co-location cost more as α grows.
2. **Heavier migration cost.** The migration cost used by Eva's
   Full-vs-Partial Reconfiguration decision is multiplied by 1 / (1 − α), so Eva-JCT
   reconfigures less often.
3. **Packing check.** A task is only packed onto an instance if this does not
   lower the total JCT-aware value of the tasks already there.

With α = 0, Eva-JCT behaves exactly like Eva: both give the same cost to the
cent. As α approaches 1, any slowdown or migration becomes too expensive, so
Eva-JCT stops packing tasks together and behaves like No-Packing; in our runs,
α = 0.9 and α = 0.95 already gave the same results as No-Packing. The value of
α is given on the command line with `--alphas` (fractions such as `1/3` are
accepted).

---

## Installation

Python 3.10 is recommended. From the repository root:

```bash
pip install -r requirements.txt
```

No cloud account is needed. The simulation runs entirely on your computer.

---

## Running the experiments

**All commands are run from `src/`**, because the configuration files use paths
relative to it.

```bash
cd src
```

### 1. Quick test (200 jobs, about 3–5 minutes)

```bash
python experiment_driver_alibaba.py --durations small --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --out-dir simulation_experiments/test
```

Expected result (small differences of about 1% are normal between machines):

| Scheduler | Total cost | Norm. | JCT (h) |
|---|---:|---:|---:|
| No-Packing | $20,736 | 100% | 17.67 |
| Eva | ≈ $15,300 | ≈ 74% | ≈ 19.7 |
| Eva-JCT α = 0.5 | ≈ $14,600 | ≈ 70% | ≈ 18.7 |

### 2. Main experiment (6,274 jobs)

```bash
python experiment_driver_alibaba.py --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --alphas 1/3 0.5 2/3 0.8 --parallel 2
```

On a laptop, one full run takes about 1 h for No-Packing and 2–3.5 h for Eva or
Eva-JCT. `--parallel 2` runs two simulations at the same time; use a higher
value only if you have enough CPU cores and memory.
Runs that already have a finished result are skipped, so you can stop and
restart the command. Add `--rerun` to force them again.

To print the results table again without running anything:

```bash
python experiment_driver_alibaba.py --summary-only
```

### 3. Multi-trace study and choice of α (200-job traces)

```bash
python run_seed_study.py --durations alibaba                                    # No-Packing, Eva, Eva-JCT (α = 0.5) on 3 traces
python run_seed_study.py --durations gavel                                      # same with Gavel durations
python run_seed_study.py --durations alibaba --alpha-sweep 0.2 1/3 0.5 2/3 0.8  # sensitivity to α
```

### 4. Regenerating the traces (optional)

The traces are already included. To rebuild them from the raw Alibaba data:

```bash
cd pai_trace
python generate_alibaba_traces.py
```

The script checks that it regenerates the original `pai_full.json` exactly and
prints duration statistics for both traces.

### Main options of `experiment_driver_alibaba.py`

| Option | Meaning |
|---|---|
| `--durations {alibaba,gavel,small}` | Trace: 6,274 jobs with Alibaba durations (default), 6,274 jobs with Gavel durations, or 200 jobs |
| `--schedulers` | Any of `NaiveScheduler` (No-Packing), `EVAGangScheduler` (Eva), `EVAJCTScheduler` (Eva-JCT) |
| `--alphas` | Values of α for Eva-JCT, 0 ≤ α < 1, one run per value (default `0.5`); fractions such as `1/3` are accepted |
| `--parallel N` | Number of simulations run at the same time (default 2) |
| `--out-dir` | Results folder (default `simulation_experiments/<durations>`) |
| `--rerun` | Run again even if a finished result exists |
| `--summary-only` | Only print the table from finished runs |

---

## How a simulation works

```
openb_pod_list_default.csv ─► trace_generator.py ─► pai_full_alibaba.json ─┐
                                                                             │
experiment_driver_alibaba.py ─► config.json ─► eva_simulate.py ◄────────────┘
                                                   │   (one process per run)
                     ┌─────────────────────────────┼──────────────────────────┐
                     │  Simulator  ◄── gRPC ──►  Master ──► Scheduler          │
                     │  (simulated cloud)        (cluster manager)             │
                     │        └──► Submission manager ──┘                      │
                     └─────────────────────────────────────────────────────────┘
                                                   │
                                     log.txt + report.json
                                                   │
                                     summarize_alibaba.py ─► summary.json / table
```

1. **Arrival.** The simulator advances time in one-second steps. When a job's
   arrival time is reached, it submits the job to the submission manager,
   which forwards it to the master.
2. **Scheduling.** Every 300 simulated seconds the simulator starts a
   scheduling round. The master gives the cluster state to the scheduler, which
   returns a planned configuration: which instances to run and which tasks go on
   each.
3. **Commands.** The master turns the difference between the current and the
   planned configuration into commands: launch or terminate an instance, start
   its worker, launch or kill a task.
4. **Delays.** The simulator completes each command after a realistic delay
   (for example 22 s to start a `p3.2xlarge`, 51 s to start its worker, 100 s
   for the worker to register) and then notifies the master.
5. **Execution.** A running job progresses by its current throughput each
   second. The throughput is 1 alone on an instance and lower when the task
   shares the instance, according to slowdowns measured on real hardware.
6. **Billing.** Each second, the per-second price of every running instance is
   added to the total cost. The run ends when all jobs are done and no instance
   is left.

---

## Repository structure and role of each file

Files marked ★ were added by us; files marked ✎ were modified.

```
Eva-JCT/
├── README.md ★               this file
├── LICENSE                   Apache 2.0 license of the original Eva artifact
├── requirements.txt          Python dependencies
├── .gitignore
├── paper/ ★                  LaTeX sources and PDFs of our paper and technical report
└── src/                      all code; run every command from here
    ├── eva_simulate.py
    ├── submission_manager.py
    ├── experiment_driver_alibaba.py ★
    ├── experiment_driver_full.py
    ├── run_seed_study.py ★
    ├── simulator/
    ├── master/
    │   └── scheduler/
    ├── cloud_provisioner/
    ├── rpc/
    ├── simulation/
    │   ├── config/
    │   └── contention_map/
    ├── pai_trace/
    │   └── traces/
    ├── workloads/
    ├── parse_report/
    └── simulation_experiments/ ★
```

### Entry points and experiment scripts (`src/`)

| File | Role |
|---|---|
| `eva_simulate.py` | Runs **one** simulation. Reads a JSON configuration, starts the simulator, the master, and the submission manager, and runs until all jobs are finished. |
| `submission_manager.py` | Receives submitted jobs (here from the simulator) and forwards them to the master. |
| `experiment_driver_alibaba.py` ★ | **Main script.** Picks a trace, creates one configuration per scheduler and α, runs the simulations in parallel, retries runs that fail at startup, skips finished runs, and prints the results table. |
| `experiment_driver_full.py` | The authors' original driver. We reuse its `generate_config()` so our runs use exactly the authors' settings (300 s scheduling interval, 0.95 default slowdown, instance catalog, ports). |
| `run_seed_study.py` ★ | Generates extra 200-job traces with different random seeds, runs No-Packing, Eva, and Eva-JCT on each, and compares them with Eva on the same trace. `--alpha-sweep` runs the sensitivity study. |
| `__init__.py` | Makes `src/` a Python package. |

### Simulated cloud (`src/simulator/`)

| File | Role |
|---|---|
| `simulator.py` | Main loop: advances time, triggers job arrivals and scheduling rounds, updates job progress and slowdowns, and adds up the cost. Prints the running cost every 10,000 simulated seconds and the final `Total cost`. |
| `commands.py` | Commands the master can send (launch/terminate instance, start worker, launch/kill task) and the delay of each. |
| `events.py` | Events that complete those commands, plus job arrival, scheduling round, and task completion. |
| `job.py`, `task.py`, `instance.py`, `instance_type.py` | The simulator's view of jobs, tasks, instances, and instance types. |
| `custom_logging.py` | Log format. |
| `__init__.py` | Exposes `Simulator`. |

### Cluster manager (`src/master/`)

| File | Role |
|---|---|
| `master.py` | Keeps the cluster state, calls the scheduler every round, converts the plan into commands (its `_simulate_*` methods send them to the simulator instead of AWS), updates the throughput table, and writes `report.json`. |
| `job.py`, `task.py`, `instance.py`, `command.py` | The master's view of jobs, tasks, instances, and commands, including a job's migration cost. |
| `custom_logging.py`, `__init__.py` | Log format; exposes `Master`. |

### Schedulers (`src/master/scheduler/`)

| File | Class | Role |
|---|---|---|
| `scheduler.py` | `Scheduler` | Base class: common interface and feasibility checks. |
| `naive_scheduler.py` | `NaiveScheduler` | **No-Packing** baseline: each task on its own cheapest instance. |
| `eva_gang_scheduler.py` | `EVAGangScheduler` | **Eva**: reservation prices, Full and Partial Reconfiguration, migration-aware choice. |
| `eva_jct_scheduler.py` ★ | `EVAJCTScheduler` | **Eva-JCT**: subclass of Eva with the three changes described above; parameter `alpha`. |
| `__init__.py` ✎ | | Imports the three schedulers so they can be selected by name in the configuration. |

### Instance catalog and communication

| File | Role |
|---|---|
| `cloud_provisioner/ec2_provisioner.py`, `instance_type.py`, `__init__.py` | Load the instance catalog (types, capacities, prices). In simulation mode nothing is sent to AWS. |
| `cloud_provisioner/ec2_utils.py` | AWS helper functions; imported by the provisioner but not called in simulation. |
| `rpc/*_client.py`, `rpc/*_server.py` | gRPC clients and servers that connect the simulator, master, submission manager, and event receiver. |
| `rpc/*_pb2.py`, `rpc/*_pb2_grpc.py` | Code generated from the gRPC interface definitions. |
| `rpc/worker_client.py`, `rpc/worker_pb2*.py` | Worker interface; not used in simulation but imported by `master.py`, so it must stay. |

### Simulation inputs

| File | Role |
|---|---|
| `simulation/config/ec2_config_virt.json` | Instance catalog: 21 AWS instance types (P3, C7i, R7i) with capacity [GPU, CPU, memory], hourly price, and launch delays. |
| `simulation/contention_map/contention_map.pkl` | Throughputs measured on real instances for combinations of co-located workloads. Missing combinations use 0.95 per co-located task. |
| `pai_trace/openb_pod_list_default.csv` | Raw Alibaba `cluster-trace-gpu-v2023` pod list. |
| `pai_trace/trace_generator.py` | Turns pods into jobs: filters pods, draws Poisson arrivals (20 min mean), assigns one of 9 workloads, sets durations. |
| `pai_trace/generate_alibaba_traces.py` ★ | Calls the generator with the paper's settings (seed 3) and writes both full traces. |
| `pai_trace/traces/pai_full_alibaba.json` ★ | 6,274 jobs, Alibaba durations (main experiments). |
| `pai_trace/traces/pai_full.json` | 6,274 jobs, Gavel durations (shipped with Eva). |
| `pai_trace/traces/pai_200.json` | First 200 jobs of `pai_full.json` (quick test). |
| `workloads/workload_catalog.json` | Resource demand, throughput, and delays of the 9 workloads, used by the trace generator. |

Each job in a trace has an arrival time, a duration, a number of iterations, a
standalone throughput, and one or more tasks with a demand
`[GPUs, CPUs, memory GB]` and delays for fetching, killing, and uploading.

### Analysis (`src/parse_report/`)

| File | Role |
|---|---|
| `summarize_alibaba.py` ★ | Computes all metrics from `log.txt` and `report.json` (or `report.json.gz`) and prints the results table. |
| `utils.py` | The authors' analysis module; imported by `experiment_driver_full.py`. |

---

## Outputs and metrics

Each run writes a folder in `src/simulation_experiments/<trace>/`, named after
the scheduler, α, and the trace, e.g.
`alibaba/EVAJCTScheduler-alpha0.5_pai_full_alibaba/`:

| File | Content |
|---|---|
| `config.json` | Exact configuration of the run |
| `log.txt` | Progress messages, running cost, and final `Total cost` |
| `report.json.gz` | Full history of every job, task, and instance (compressed) |

The folder also contains `summary.json` with the metrics of all runs.

| Metric | Definition |
|---|---|
| Total cost | Sum over instances of hourly price × time the instance was up |
| Norm. cost | Total cost / No-Packing total cost |
| Tasks / instance | Running tasks divided by running instances, averaged every 300 s |
| Norm. throughput | Mean throughput of running tasks relative to running alone |
| JCT | Mean time from job arrival to job completion |
| Idle time | JCT minus execution time (waiting and reconfiguration time) |

Results included in this repository:

| Folder | Content |
|---|---|
| `simulation_experiments/alibaba/` | Full-trace runs: No-Packing, Eva, Eva-JCT with α = 1/3, 0.5, 2/3, 0.8 |
| `simulation_experiments/small/` | 200-job runs |
| `simulation_experiments/seed_study_results_cloud/` | Multi-trace study and α sweep (summaries) |
| `simulation_experiments/alibaba_results_cloud/` | Logs of early runs used to check the reproduction |

---

## Files removed from the original artifact

The original Eva artifact also supports running jobs on real AWS instances.
Those parts are not needed for the simulation and were removed: the real
training code in `workloads/*/`, the worker node (`worker/`, `eva_iterator/`),
S3 storage (`storage_manager/`), the programs and scripts for the real cluster
(`eva_master.py`, `eva_worker.py`, `eva_submit.py`, `run_*.sh`, `Makefile`,
AWS configuration files, `eurosys_artifacts_eval/`), the schedulers we did not
study (Stratus, Synergy, Owl, Eva ablations), and old analysis scripts. They
are still available in the [original repository](https://github.com/uw-mad-dash/Eva)
and in the history of this one.

---

## Citation and license

If you use this code, please cite the original Eva paper:

```bibtex
@inproceedings{chang2025eva,
  title     = {Eva: Cost-Efficient Cloud-Based Cluster Scheduling},
  author    = {Chang, Tzu-Tao and Venkataraman, Shivaram},
  booktitle = {Proceedings of the 20th European Conference on Computer Systems (EuroSys)},
  year      = {2025},
  doi       = {10.1145/3689031.3717483}
}
```

The trace is derived from the Alibaba `cluster-trace-gpu-v2023` dataset
(Weng et al., USENIX ATC 2023).

This repository is distributed under the Apache License 2.0, like the original
Eva artifact (see `LICENSE`). Our changes to the original files are listed in
this README.
