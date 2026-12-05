"""
EVAJCTScheduler: Eva extended with job completion time (JCT) in its objective.

The Eva paper (Sec. 6.3) notes that packing raises JCT by 5-16% and leaves
"consider JCT as part of the objective" as future work. This scheduler does that
with one parameter, `jct_weight` (beta):

    every hour a job is delayed is charged beta x (the job's own hourly price)

where a job's hourly price p is the cost of the cheapest instance type that fits it
on its own (the price Eva already uses in its reservation prices).

Objective: minimize  provisioning cost + beta * sum_jobs(p_job * delay_hours_job)

Delays come from two sources, and both are priced:

1. Co-location slowdown. A task running at normalized throughput c makes c units of
   progress per second, so it loses (1 - c) seconds of progress per second. Eva's
   throughput-normalized reservation price of a task is p * c. Here it becomes

        RP_jct = p * c  -  beta * p * (1 - c)

   so packing a set of tasks onto an instance is only "worth it" when the provisioning
   saving also pays for the JCT increase it causes (Algorithm 1's RP test is unchanged,
   it just uses RP_jct).

2. Migration / launch delay. Eva already charges a moved job
   migration_time * p (Job.get_migration_cost). The job also makes no progress during
   that time, so the JCT term adds beta * migration_time * p.

In addition, when a task is packed onto an instance that is already in the plan, the
move must not lower the total JCT-adjusted reservation price of that instance (it must
be worth more than the slowdown it causes to the tasks already there). With beta = 0
this check is skipped, so `jct_weight=0` behaves exactly like EVAGangScheduler.

beta = 0      -> Eva (cost only)
beta -> inf   -> no co-location at all (No-Packing)
in between    -> a cost / JCT trade-off curve

Changes from EVAGangScheduler are marked with "# [JCT]".
"""
import copy

import numpy as np

from .eva_gang_scheduler import EVAGangScheduler


class EVAJCTScheduler(EVAGangScheduler):
    def __init__(self, default_contention_rate=0.95, jct_weight=1.0):
        super().__init__(default_contention_rate=default_contention_rate)
        self.jct_weight = float(jct_weight)  # [JCT] beta

    def get_report(self):
        report = super().get_report()
        report["jct_weight"] = self.jct_weight
        return report

    # ------------------------------------------------------------------ #
    # [JCT] 1. JCT-aware throughput-normalized reservation price
    # ------------------------------------------------------------------ #
    def get_opportunity_cost(self, task_ids, tasks, jobs, instance_types, task_to_min_it_map,
                             contention_map, for_top_down=False, current_it_id=None):
        total_opportunity_cost = 0
        for task_id in task_ids:
            key, value = self.get_contention_map_kv_pair(task_id, task_ids, tasks, jobs)
            contention_rate = self.get_contention_rate(key, value, contention_map)
            job_id = tasks[task_id].job_id
            if for_top_down:
                # same multi-task (gang) adjustment as Eva
                contention_rate = max(0, 1 - (1 - contention_rate) * len(jobs[job_id].task_ids))
            price = instance_types[task_to_min_it_map[task_id]].cost
            # Eva: price * c        JCT-aware: price * c - beta * price * (1 - c)
            total_opportunity_cost += price * contention_rate - self.jct_weight * price * (1 - contention_rate)
        return total_opportunity_cost

    # ------------------------------------------------------------------ #
    # [JCT] 2. migrations also delay the moved jobs
    # ------------------------------------------------------------------ #
    def calculate_migration_cost(self, current_config, planned_config, jobs, tasks, instance_types):
        moved_jobs = set()
        for instance_id in planned_config:
            for task_id in planned_config[instance_id]:
                if instance_id not in current_config or task_id not in current_config[instance_id]:
                    moved_jobs.add(tasks[task_id].job_id)
        # get_migration_cost = migration_time * job's price per second;
        # the JCT penalty for the same idle time is beta times that.
        task_cost = (1 + self.jct_weight) * sum(jobs[job_id].get_migration_cost(tasks) for job_id in moved_jobs)
        instance_cost = sum(instance_types[instance_id[1]].cost / 3600 * 300
                            for instance_id in planned_config if type(instance_id) is tuple)
        return task_cost + instance_cost

    # ------------------------------------------------------------------ #
    # [JCT] 3. only pack onto an existing instance if it is not harmful
    # ------------------------------------------------------------------ #
    def _pack_onto_planned_instances(self, planned_config, candidate_task_ids, instances, instance_types,
                                     task_to_min_it_map, tasks, jobs, contention_map):
        """Greedy loop shared by Eva's global and local updates (identical to Eva when beta = 0)."""
        while True:
            best_instance_id = None
            best_score = (-1, False, -1)
            best_task_id = None
            for task_id in candidate_task_ids:
                task = tasks[task_id]
                for instance_id in planned_config:
                    instance = instances[instance_id]
                    it_family = instance_types[instance.instance_type_id].family
                    if it_family not in task.demand_dict:
                        continue
                    full_capacity = copy.copy(instance_types[instance.instance_type_id].capacity)
                    capacity = full_capacity - sum([tasks[t].demand_dict[it_family] for t in planned_config[instance_id]],
                                                   np.zeros(len(full_capacity)))
                    if not np.all(task.demand_dict[it_family] <= capacity):
                        continue
                    existing_task_ids = planned_config[instance_id]
                    new_value = self.get_opportunity_cost(existing_task_ids + [task_id], tasks, jobs, instance_types,
                                                          task_to_min_it_map, contention_map)
                    if self.jct_weight > 0:  # [JCT]
                        old_value = self.get_opportunity_cost(existing_task_ids, tasks, jobs, instance_types,
                                                              task_to_min_it_map, contention_map)
                        if new_value < old_value:
                            continue  # the slowdown it causes outweighs what the task is worth there
                    score = (
                        new_value,
                        instance_id is not None and tasks[task_id].instance_id == instance_id,
                        self.get_alignment_score(task.demand_dict[it_family], capacity, full_capacity),
                    )
                    if score > best_score:
                        best_score = score
                        best_instance_id = instance_id
                        best_task_id = task_id
            if best_instance_id is None:
                break
            planned_config[best_instance_id].append(best_task_id)
            candidate_task_ids.remove(best_task_id)

    def global_update_planned_config(self, planned_config, task_ids, instances, instance_types,
                                     task_to_min_it_map, tasks, jobs, contention_map):
        initial_task_ids = copy.copy(task_ids)
        self._pack_onto_planned_instances(planned_config, task_ids, instances, instance_types,
                                          task_to_min_it_map, tasks, jobs, contention_map)
        planned_config = self.top_down_provisioning(
            planned_config=planned_config, task_ids=task_ids, instances=instances,
            instance_types=instance_types, task_to_min_it_map=task_to_min_it_map,
            tasks=tasks, jobs=jobs, contention_map=contention_map)
        assigned = [t for i in planned_config for t in planned_config[i]]
        assert len(assigned) == len(set(assigned))
        assert all(t in assigned for t in initial_task_ids)
        return planned_config

    def local_update_planned_config(self, planned_config, task_ids, instances, instance_types,
                                    task_to_min_it_map, tasks, jobs, contention_map):
        initial_task_ids = copy.copy(task_ids)
        # same candidate selection as Eva's Partial Reconfiguration
        candidate_task_ids = [t for t in task_ids if tasks[t].instance_id is None]
        for instance_id in instances:
            if instance_id in planned_config:
                continue
            it_id = instances[instance_id].instance_type_id
            committed = instances[instance_id].committed_task_ids
            opportunity_cost = self.get_opportunity_cost(committed, tasks, jobs, instance_types,
                                                         task_to_min_it_map, contention_map, for_top_down=False)
            if opportunity_cost < instance_types[it_id].cost and \
                    not (len(committed) == 1 and task_to_min_it_map[committed[0]] == it_id):
                candidate_task_ids.extend(committed)
        for task_id in task_ids:
            if task_id not in candidate_task_ids:
                planned_config.setdefault(tasks[task_id].committed_instance_id, []).append(task_id)

        self._pack_onto_planned_instances(planned_config, candidate_task_ids, instances, instance_types,
                                          task_to_min_it_map, tasks, jobs, contention_map)
        planned_config = self.top_down_provisioning(
            planned_config=planned_config, task_ids=candidate_task_ids, instances=instances,
            instance_types=instance_types, task_to_min_it_map=task_to_min_it_map,
            tasks=tasks, jobs=jobs, contention_map=contention_map)
        assigned = [t for i in planned_config for t in planned_config[i]]
        assert len(assigned) == len(set(assigned))
        assert all(t in assigned for t in initial_task_ids)
        return planned_config
