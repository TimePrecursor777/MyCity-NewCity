#!/usr/bin/env bash
# Rebuild web/city3d/data.json with several plans for the viewer's plan picker, then add terrain.
# Usage: scripts/update_viewer_plans.sh "Label 1=PLAN1.city.json.gz" "Consensus plan=runs/consensus.city.json.gz" ...
# The plan whose label or file name contains "consensus" is shown first. Needs the OSM-free export only.
set -e
args=()
for p in "$@"; do args+=(--label "${p%%=*}" --plan "${p#*=}"); done
python scripts/export_3d.py "${args[@]}"
python scripts/export_terrain.py
