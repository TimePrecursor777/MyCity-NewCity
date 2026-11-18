# Goals

## Why this exists
A thought experiment: **what if Hamilton, New Zealand were optimised and rebuilt?**
It is a personal and learning project, built so others can try it too. It is not
a tool for making real planning decisions.

## What it should do
1. **Show how a city works.** Roads, suburbs, traffic, time of day and roadworks
   all affect each other, and every result is explained in plain words.
2. **Rebuild, not just tidy.** The optimiser can propose bold changes: new
   arterial roads, large shifts of homes and jobs, as well as small tweaks.
3. **Be easy to run.** A desktop program, no web service, and installable by
   someone who is not a programmer.
4. **Be honest.** Results are labelled as rough and good for comparing options,
   not for predicting exact traffic on a given road.

## How we judge it
- Overall traffic is the right size and the model reproduces the main patterns
  (see `docs/explain/08-hamilton.md`).
- The optimiser's plans are stable: the same changes keep appearing across
  random seeds.
- Every plan says what changed and why.

The detailed model accuracy targets used by traffic engineers (GEH below 5 at
85% of sites) are not goals here. The open data cannot reach them, and further
tuning stopped helping.

## What is deliberately left out
Buses, walking and cycling as separate choices, signal timings (not public) and
turning movements. See "Known limits" in `docs/explain/08-hamilton.md`.
