# Eva-JCT: Balancing Cost and Job Completion Time in Cloud-Based Cluster Scheduling

This repository contains the code, traces, and results of our course project at
Carleton University (Cloud and Data Center Networking):

1. **Reproduction** of the Alibaba production-trace simulation (6,274 jobs) of
   *Eva: Cost-Efficient Cloud-Based Cluster Scheduling* (Chang and Venkataraman,
   EuroSys 2025).
2. **Eva-JCT**, an extension of Eva that puts job completion time (JCT) in the
   scheduling objective, which the Eva paper leaves as future work.

**Authors:** Caleb Ludinga Lodi and Oluwakolade Ejiwunmi, School of Information
Technology, Carleton University.

---

## Contents

1. [What Eva-JCT changes](#1-what-eva-jct-changes)
2. [Installation](#2-installation)
3. [How a simulation works](#3-how-a-simulation-works)
4. [Running the experiments](#4-running-the-experiments)
5. [Repository structure and role of each file](#5-repository-structure-and-role-of-each-file)
6. [Outputs and metrics](#6-outputs-and-metrics)

---

## 1. What Eva-JCT changes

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

With α = 0, Eva-JCT behaves exactly like Eva: both give the same cost to the cent. 
As α approaches 1, any slowdown or migration becomes too expensive, 
so Eva-JCT stops packing tasks together and behaves like No-Packing. 
In our 200-job runs, α = 0.9 and α = 0.99 already give the same results as No-Packing.
The value of α is given on the command line with `--alphas` (fractions such as
`1/3` are accepted).

---

## 2. Installation

Python 3.10 is recommended. From the repository root:

```bash
pip install -r requirements.txt
```

No cloud account is needed. The simulation runs entirely on your computer.

---

## 3. How a simulation works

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

## 4. Running the experiments

Run every command from `src/`, because the configuration files use paths
relative to it:

```bash
cd src
```

Each command runs No-Packing, Eva, and Eva-JCT for every value of α given
after `--alphas`, two simulations at a time (`--parallel 2`, the default), and
prints the results table at the end. Runs that already have a finished result
are skipped, so a command can be stopped and started again; add `--rerun` to
force a run again, or `--summary-only` to only print the table.

| `--durations` | Trace | Jobs | Results folder |
|---|---|---:|---|
| `small_alibaba` | `pai_200_alibaba.json`, Alibaba durations | 200 | `src/simulation_experiments/small_alibaba/` |
| `small` | `pai_200.json`, Gavel durations | 200 | `src/simulation_experiments/small/` |
| `alibaba` | `pai_full_alibaba.json`, Alibaba durations | 6,274 | `src/simulation_experiments/alibaba/` |
| `gavel` | `pai_full.json`, Gavel durations | 6,274 | `src/simulation_experiments/gavel/` |

The two full traces (6,274 jobs) have the same jobs and differ only in how long
each job runs: a job lasts **9.1 h** on average with Alibaba durations and
**16.7 h** with Gavel durations.

The times below are for a 4-core laptop. In PowerShell, keep the quotes around
`"1/3"` and `"2/3"`. For the long experiments, keep the laptop plugged in and
turn off sleep, which pauses the simulations (on Windows:
`powercfg /change standby-timeout-ac 0`).

### 1. 200 jobs – Alibaba durations, about 2–3 minutes

```bash
python experiment_driver_alibaba.py --durations small_alibaba --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --alphas 0 "1/3" 0.5 "2/3" 0.8 0.9 0.99
```

```
Scheduler       Total cost ($)   Norm.  Tasks/inst  Norm.tput  JCT (h)  Idle (h)    Finished
--------------------------------------------------------------------------------------------
No-Packing               2,023    100%        0.95       1.00     1.49      0.10    200/200
Eva                      1,331     66%        2.12       0.94     1.60      0.10    200/200
Eva-JCT α=0              1,331     66%        2.12       0.94     1.60      0.10    200/200
Eva-JCT α=0.33           1,272     63%        1.92       0.96     1.56      0.10    200/200
Eva-JCT α=0.5            1,278     63%        1.74       0.96     1.55      0.10    200/200
Eva-JCT α=0.67           1,336     66%        1.49       0.98     1.52      0.10    200/200
Eva-JCT α=0.8            1,459     72%        1.15       0.98     1.48      0.08    200/200
Eva-JCT α=0.9            2,014    100%        0.96       1.00     1.48      0.10    200/200
Eva-JCT α=0.99           2,014    100%        0.96       1.00     1.48      0.10    200/200
```

α = 0 gives exactly Eva's result. With α = 0.33, Eva-JCT is 4.4% cheaper than
Eva and its JCT is 2.5% lower. Higher values of α keep lowering JCT but cost
more, and from α = 0.9 on Eva-JCT behaves like No-Packing.

### 2. 200 jobs – Gavel durations, about 5–10 minutes

```bash
python experiment_driver_alibaba.py --durations small --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --alphas 0 "1/3" 0.5 "2/3" 0.8 0.9 0.99
```

```
Scheduler       Total cost ($)   Norm.  Tasks/inst  Norm.tput  JCT (h)  Idle (h)    Finished
--------------------------------------------------------------------------------------------
No-Packing              20,736    100%        1.00       1.00    17.67      0.10    200/200
Eva                     15,305     74%        1.51       0.91    19.65      0.15    200/200
Eva-JCT α=0             15,305     74%        1.51       0.91    19.65      0.15    200/200
Eva-JCT α=0.33          14,630     71%        1.83       0.93    18.97      0.13    200/200
Eva-JCT α=0.5           14,562     70%        1.76       0.95    18.72      0.10    200/200
Eva-JCT α=0.67          15,391     74%        1.37       0.97    18.13      0.09    200/200
Eva-JCT α=0.8           16,338     79%        1.11       0.99    17.82      0.10    200/200
Eva-JCT α=0.9           20,730    100%        1.00       1.00    17.67      0.10    200/200
Eva-JCT α=0.99          20,730    100%        1.00       1.00    17.67      0.10    200/200
```

With α = 0.5, Eva-JCT is 4.9% cheaper than Eva and its JCT is 4.7% lower.
α = 0.67 and 0.8 lower JCT further, but cost more than Eva; α = 0.9 and 0.99
give the same JCT as No-Packing.

### 3. Main experiment – Alibaba durations (6,274 jobs), about 8–12 hours

```bash
python experiment_driver_alibaba.py --durations alibaba --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --alphas "1/3" 0.5 "2/3" 0.8 0.9 0.99
```

```
Scheduler       Total cost ($)   Norm.  Tasks/inst  Norm.tput  JCT (h)  Idle (h)    Finished
--------------------------------------------------------------------------------------------
No-Packing             442,334    100%        0.99       1.00     9.18      0.10   6274/6274
Eva                    279,410     63%        2.44       0.89    10.93      0.12   6274/6274
Eva-JCT α=0.33         280,270     63%        1.99       0.93    10.07      0.09   6274/6274
Eva-JCT α=0.5          273,761     62%        1.85       0.95     9.82      0.09   6274/6274
Eva-JCT α=0.67         275,940     62%        1.51       0.97     9.60      0.10   6274/6274
Eva-JCT α=0.8          299,286     68%        1.24       0.99     9.42      0.08   6274/6274
```

Results for α = 0.9 and α = 0.99 will be added when these runs finish.

With α = 0.5, Eva-JCT is 2.0% cheaper than Eva and its mean JCT is 10.2% lower;
Eva's JCT overhead over No-Packing drops from +19.1% to +7.0%. Most of the gain
comes from fewer reconfigurations: migrations per job drop from 3.88 to 0.96.
One run takes about 1 h for No-Packing and 2–3.5 h for Eva or Eva-JCT.
α = 0 is not run on the full traces, because it gives exactly Eva's result.

### 4. Main experiment – Gavel durations (6,274 jobs), about 15–23 hours

```bash
python experiment_driver_alibaba.py --durations gavel --schedulers NaiveScheduler EVAGangScheduler EVAJCTScheduler --alphas "1/3" 0.5 "2/3" 0.8 0.9 0.99
```

Results will be added when the runs finish. Gavel jobs last almost twice as
long on average as Alibaba jobs (16.7 h against 9.1 h), so each run takes
longer: about 4–6 h for Eva or Eva-JCT.

---

## 5. Repository structure and role of each file

```
Eva-JCT/
├── README.md               this file
├── LICENSE                   Apache 2.0 license of the original Eva artifact
├── requirements.txt          Python dependencies
├── .gitignore
├── paper/                  LaTeX sources and PDFs of our paper and technical report
└── src/                      all code; run every command from here
    ├── eva_simulate.py
    ├── submission_manager.py
    ├── experiment_driver_alibaba.py
    ├── experiment_driver_full.py
    ├── run_seed_study.py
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
    └── simulation_experiments/
```

### Entry points and experiment scripts (`src/`)

| File | Role |
|---|---|
| `eva_simulate.py` | Runs **one** simulation. Reads a JSON configuration, starts the simulator, the master, and the submission manager, and runs until all jobs are finished. |
| `submission_manager.py` | Receives submitted jobs (here from the simulator) and forwards them to the master. |
| `experiment_driver_alibaba.py` | **Main script.** Picks a trace, creates one configuration per scheduler and α, runs the simulations in parallel, retries runs that fail at startup, skips finished runs, and prints the results table. |
| `experiment_driver_full.py` | The authors' original driver. We reuse its `generate_config()` so our runs use exactly the authors' settings (300 s scheduling interval, 0.95 default slowdown, instance catalog, ports). |
| `run_seed_study.py` | Generates extra 200-job traces with different random seeds, runs No-Packing, Eva, and Eva-JCT on each, and compares them with Eva on the same trace. `--alpha-sweep` runs the sensitivity study. |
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
| `eva_jct_scheduler.py` | `EVAJCTScheduler` | **Eva-JCT**: subclass of Eva with the three changes described above; parameter `alpha`. |
| `__init__.py` | | Imports the three schedulers so they can be selected by name in the configuration. |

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
| `pai_trace/generate_alibaba_traces.py` | Calls the generator with the paper's settings (seed 3) and writes `pai_full_alibaba.json` and `pai_200_alibaba.json`. Run `python pai_trace/generate_alibaba_traces.py` from `src/` to rebuild them; it also checks that it regenerates `pai_full.json` exactly. |
| `pai_trace/traces/pai_full_alibaba.json` | 6,274 jobs, Alibaba durations (main experiments). |
| `pai_trace/traces/pai_full.json` | 6,274 jobs, Gavel durations (shipped with Eva). |
| `pai_trace/traces/pai_200.json` | First 200 jobs of `pai_full.json` (Gavel durations, shipped with Eva). |
| `pai_trace/traces/pai_200_alibaba.json` | 200 jobs sampled at random (seed 3), Alibaba durations. The first 200 jobs of the Alibaba trace are not used because a few of them run for months, which makes a short simulation take hours. |
| `workloads/workload_catalog.json` | Resource demand, throughput, and delays of the 9 workloads, used by the trace generator. |

Each job in a trace has an arrival time, a duration, a number of iterations, a
standalone throughput, and one or more tasks with a demand
`[GPUs, CPUs, memory GB]` and delays for fetching, killing, and uploading.

### Analysis (`src/parse_report/`)

| File | Role |
|---|---|
| `summarize_alibaba.py` | Computes all metrics from `log.txt` and `report.json` (or `report.json.gz`) and prints the results table. |
| `utils.py` | The authors' analysis module; imported by `experiment_driver_full.py`. |

---

## 6. Outputs and metrics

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
| `simulation_experiments/small_alibaba/` | Experiment 1: 200 jobs, Alibaba durations |
| `simulation_experiments/small/` | Experiment 2: 200 jobs, Gavel durations |
| `simulation_experiments/alibaba/` | Experiment 3: 6,274 jobs, Alibaba durations |
| `simulation_experiments/gavel/` | Experiment 4: 6,274 jobs, Gavel durations |
| `simulation_experiments/seed_study_results_cloud/` | Multi-trace study and α sweep (summaries) |
| `simulation_experiments/alibaba_results_cloud/` | Logs of early runs used to check the reproduction |

---
