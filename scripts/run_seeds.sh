#!/usr/bin/env bash
# Run the rebuild optimiser for several seeds, one after another, each using all workers.
# Usage: scripts/run_seeds.sh "3 4 5 6" [workers] [attempts]
# Logs and plans go to runs/ (not committed). Safe to re-run after a crash: finished seeds are
# skipped and an interrupted seed resumes from its checkpoint.
set -u
SEEDS=${1:?usage: run_seeds.sh "3 4 5 6" [workers] [attempts]}
WORKERS=${2:-12}
ATTEMPTS=${3:-100}
BASE=data/hamilton/hamilton_2023_baseline.city.json.gz
mkdir -p runs
for s in $SEEDS; do
  if [ -f "runs/plan_seed$s.city.json.gz" ]; then echo "seed $s already done"; continue; fi
  echo "seed $s starting $(date +%T)"
  python -m redrawn optimise "$BASE" --iterations "$ATTEMPTS" --seed "$s" --rebuild \
    --workers "$WORKERS" --gap 1e-2 --checkpoint "runs/ck_seed$s.pkl" --resume \
    --out "runs/plan_seed$s.city.json.gz" >> "runs/seed$s.log" 2>&1
  echo "seed $s finished $(date +%T): $(grep -m1 '^Search score' runs/seed$s.log)"
done
echo "== summary =="
grep -H "^Search score" runs/seed*.log
