#!/usr/bin/env bash
# Run the rebuild optimiser for several seeds, one after another, each using "auto" workers (all cores but ~6, at low priority; REDRAWN_RESERVE, REDRAWN_NICE override).
# Usage: scripts/run_seeds.sh "3 4 5 6" [workers|auto|all] [attempts] [extra optimise flags, e.g. --districts] [run dir]
# Logs and plans go to $RUNS/ (not committed). Safe to re-run after a crash: finished seeds are
# skipped and an interrupted seed resumes from its checkpoint.
set -u
SEEDS=${1:?usage: run_seeds.sh "3 4 5 6" [workers|auto|all] [attempts]}
WORKERS=${2:-auto}
ATTEMPTS=${3:-100}
EXTRA=${4:---rebuild}
RUNS=${5:-runs}
BASE=${BASE:-data/hamilton/hamilton_2023_baseline.city.json.gz}   # set BASE to start from another city, e.g. a consensus plan
mkdir -p "$RUNS"
for s in $SEEDS; do
  if [ -f "$RUNS/plan_seed$s.city.json.gz" ]; then echo "seed $s already done"; continue; fi
  echo "seed $s starting $(date +%T)"
  python -m redrawn optimise "$BASE" --iterations "$ATTEMPTS" --seed "$s" $EXTRA \
    --workers "$WORKERS" --gap 1e-2 --checkpoint "$RUNS/ck_seed$s.pkl" --resume \
    --out "$RUNS/plan_seed$s.city.json.gz" >> "$RUNS/seed$s.log" 2>&1
  echo "seed $s finished $(date +%T): $(grep -m1 '^Search score' $RUNS/seed$s.log)"
done
echo "== summary =="
grep -H "^Search score" $RUNS/seed*.log
