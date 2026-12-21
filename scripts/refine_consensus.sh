#!/usr/bin/env bash
# Refine a consensus plan: optimise from it with several seeds, combine those plans, score and compare.
# Usage: scripts/refine_consensus.sh START.city.json.gz "21 22 23 24" RUNDIR [workers|auto|all] [attempts]
# Plans and logs go to RUNDIR (not committed). Safe to re-run: finished seeds are skipped.
# All scores printed here are against the ORIGINAL baseline; the optimiser's own logs are relative to START.
set -eu
START=${1:?usage: refine_consensus.sh START SEEDS RUNDIR [workers|auto|all] [attempts]}
SEEDS=${2:?seeds}
RUNS=${3:?run dir}
BASELINE=data/hamilton/hamilton_2023_baseline.city.json.gz
export PYTHONPATH=.${PYTHONPATH:+:$PYTHONPATH}
BASE=$START scripts/run_seeds.sh "$SEEDS" "${4:-auto}" "${5:-100}" --districts "$RUNS"
PLANS=()
for s in $SEEDS; do PLANS+=("$RUNS/plan_seed$s.city.json.gz"); done
echo "== refined plans against the original baseline =="
python scripts/score_plan.py "$BASELINE" "${PLANS[@]}"
echo "== consensus of refined plans =="
python scripts/consensus_plan.py "$BASELINE" "$RUNS/consensus_refined.city.json.gz" "${PLANS[@]}"
python scripts/compare_plans.py "$BASELINE" "${PLANS[@]}"
