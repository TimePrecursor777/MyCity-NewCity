#!/usr/bin/env bash
# Second stage for guided plans: from each seed's homes-and-jobs plan, search for road changes only.
# Usage: scripts/road_stage.sh "3 4 5 6" [workers] [attempts] [plans dir] [extra flags e.g. --procs auto]
# Reads PLANS/plan_seed$s.city.json.gz, writes PLANS/roads/plan_seed$s.city.json.gz. Resumable.
set -u
SEEDS=${1:?usage: road_stage.sh "3 4 5 6" [workers] [attempts] [plans dir]}
WORKERS=${2:-12}; ATTEMPTS=${3:-60}; PLANS=${4:-runs/guided}; EXTRA=${5:-}
mkdir -p "$PLANS/roads"
for s in $SEEDS; do
  [ -f "$PLANS/roads/plan_seed$s.city.json.gz" ] && { echo "seed $s already done"; continue; }
  python -m redrawn optimise "$PLANS/plan_seed$s.city.json.gz" --iterations "$ATTEMPTS" --seed "$s" --roads $EXTRA \
    --workers "$WORKERS" --gap 1e-2 --checkpoint "$PLANS/roads/ck_seed$s.pkl" --resume \
    --out "$PLANS/roads/plan_seed$s.city.json.gz" >> "$PLANS/roads/seed$s.log" 2>&1
  echo "seed $s: $(grep -m1 '^Search score' $PLANS/roads/seed$s.log)"
done
