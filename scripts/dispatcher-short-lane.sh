#!/usr/bin/env bash
# The short lane (issue #1221): repeats a merge-and-cleanup pass of the start copy beside an /implement session until
# the stop file exists. Usage: scripts/dispatcher-short-lane.sh --repo <owner/repo> --stop-file <path>. The loop, its
# settings, its log and its [SHORT LANE] lines are `hpw dispatcher short-lane run` (dispatcher/short_lane.py).
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${HPW_BIN:-$dir/hpw}" dispatcher short-lane run "$@" --invoke "$dir/dispatcher-invoke.sh" --bash "$BASH"
