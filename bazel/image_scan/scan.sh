#!/usr/bin/env bash
# Usage: scan.sh <grype> <db archive> <grype config> <report> (<arch> <OCI layout dir>)...
# Scans every image before failing, so one run lists all findings.
set -euo pipefail

grype=$1 db=$2 config=$3 report=$4
shift 4

# Inside the action's own directory, not /tmp: the imported database is
# several GB.
work=$PWD/grype-work
mkdir "$work"
trap 'rm -rf "$work"' EXIT
export HOME=$work TMPDIR=$work
export GRYPE_DB_CACHE_DIR=$work/db
export GRYPE_DB_AUTO_UPDATE=false
export GRYPE_CHECK_FOR_APP_UPDATE=false

"$grype" db import "$db"

status=0
: >"$report"
while [ "$#" -gt 0 ]; do
    arch=$1 image=$2
    shift 2
    # rules_oci symlinks the layer blobs; grype refuses a symlinked blob.
    cp -RL "$image" "$work/$arch"
    echo "== linux/$arch" >>"$report"
    "$grype" "oci-dir:$work/$arch" --config "$config" --only-fixed --fail-on high >>"$report" || status=$?
done
if [ "$status" -ne 0 ]; then
    cat "$report" >&2
    exit "$status"
fi
