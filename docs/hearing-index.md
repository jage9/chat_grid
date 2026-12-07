# Indexed voice hearing candidates

`SpatialVolumes` stores audible bounds in hierarchical buckets. Each volume uses
at most eight cells regardless of its span, and a listener point visits one cell
per occupied size level. Exact bounds and the existing spherical hearing check
filter candidates before acoustic wall tracing.

The voice projection updates one source volume after committed movement. Roster
membership, restoration or a changed hearing radius repopulates the index once,
not once per recipient. Auth and world-ready checks remain in the voice service;
the index only supplies candidates and grants no permission to receive media.

Unchanged voice plans use a semantic tuple for comparison. Full JSON snapshots
are no longer serialized merely to determine whether a packet changed. The wire
contract, barrier timeline interpolation, forwarding allowlists and output audio
remain unchanged.

The deterministic regressions compare indexed queries with brute-force bounds,
cover negative/inclusive/elevated geometry and moving/removing sources, and check
that a warm query among 1,002 peers neither scans the roster nor checks far peers.
This is the candidate-index migration for voice. The subsequent source projection
work will consume the same index for independent world sources, incremental
updates and playback-owned transient lifetimes.
