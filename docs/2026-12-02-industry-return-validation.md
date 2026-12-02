# Industry return validation incident

The December 1 fallback incorrectly subtracted two daily percentage changes and labelled the difference as a 5/20-session return. It also selected non-contiguous report dates. Those figures are invalid cumulative returns. December 1 and the initial December 2 report used this fallback; structural validation did not detect it.

Disable the fallback call in both the repository and installed daily runner. Reject artifacts with source `local_snapshot_fallback` even when `complete` is true. Run validation before updating latest files or opening a browser. Historical industry returns must use matching index closing levels over the stated trading-session horizon or a complete, same-taxonomy daily return sequence. Sparse snapshots must not substitute for this sequence.

Regression check: a fallback payload marked complete must fail validation. Keep historical report artifacts as incident evidence; do not describe their industry horizon values as valid. The provider outage and taxonomy mismatch remain operational issues requiring real data recovery.
