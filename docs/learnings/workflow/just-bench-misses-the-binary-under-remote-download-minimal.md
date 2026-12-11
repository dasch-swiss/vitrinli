---
title: "A recipe that runs a built binary from bazel-bin fails on a cache hit under --remote_download_minimal"
date: 2026-12-11
category: "workflow"
component: "build"
module: "`justfile` `bench` recipe, `.bazelrc` `build --remote_download_minimal`"
problem_type: "build-output-not-materialised"
severity: "low"
symptoms: "`just bench decode ...` failed with `./bazel-bin/src/format_handlers/decode_benchmark: No such file or directory` right after `bazel build -c opt` reported success."
root_cause: ".bazelrc sets `build --remote_download_minimal`, which leaves outputs in the remote or disk cache instead of downloading them. When the opt benchmark build is a cache hit, the binary is never written to bazel-bin, and the recipe then executes the path directly."
tags: [bazel, remote-cache, remote_download_minimal, justfile, benchmark, bazel-bin]
---

# A recipe that runs a built binary from bazel-bin fails on a cache hit under --remote_download_minimal

## Problem

`just bench <tier>` runs `bazel build -c opt //<pkg>:<tier>_benchmark` and
then executes `./bazel-bin/<pkg>/<tier>_benchmark`. Two units of the
fuzz-followups run hit `No such file or directory` for that path. The
failure reproduced on the base revision, so it is not caused by any change.

## Root Cause

`.bazelrc` sets `build --remote_download_minimal`: Bazel downloads only
what it needs to run actions, not top-level outputs. A cache hit on the
benchmark binary therefore leaves nothing in `bazel-bin`. `bazel run`
and `bazel test` fetch what they execute; a recipe that runs a path out of
`bazel-bin` does not.

## Solution

Workaround used: build with `--remote_download_toplevel` before running:

```
bazel build -c opt --remote_download_toplevel //src/format_handlers:decode_benchmark
```

The fix in the recipe is the same flag on its `bazel build` line (or
`bazel run`). Not changed in this run.

## Prevention

A recipe that executes a build output by path builds it with
`--remote_download_toplevel`, or uses `bazel run`.
