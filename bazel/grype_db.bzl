"""Repository rule for the grype vulnerability database.

The database changes about daily, so it is not pinned here: `just image-scan`
looks up the current one and passes it as `GRYPE_DB_URL` + `GRYPE_DB_SHA256`.
The archive is an input of the scan action, so a new database is a new action
key and a cached pass never outlives the database it was made with.
"""

def _grype_db_impl(ctx):
    url = ctx.getenv("GRYPE_DB_URL")
    sha256 = ctx.getenv("GRYPE_DB_SHA256")
    if not url or not sha256:
        fail("grype_db: GRYPE_DB_URL / GRYPE_DB_SHA256 are not set. Run the scan with `just image-scan`.")

    # curl, not `ctx.download`: that also stores the archive in
    # `--repository_cache`, which CI saves to the size-limited Actions cache.
    result = ctx.execute(
        ["curl", "-fsSL", "--retry", "3", "-o", "db.tar.zst", url],
        timeout = 600,
    )
    if result.return_code != 0:
        fail("grype_db: download of {} failed: {}".format(url, result.stderr))

    sha_tool = ctx.which("sha256sum")
    sha_cmd = [sha_tool] if sha_tool else ["shasum", "-a", "256"]
    result = ctx.execute(sha_cmd + ["db.tar.zst"])
    if result.return_code != 0:
        fail("grype_db: checksum tool failed: " + result.stderr)
    got_sha256 = result.stdout.split(" ")[0]
    if got_sha256 != sha256:
        fail("grype_db: sha256 mismatch for {}: expected {}, got {}".format(url, sha256, got_sha256))

    ctx.file("BUILD.bazel", 'exports_files(["db.tar.zst"], visibility = ["@@//bazel/image_scan:__pkg__"])\n')

    # Not reproducible: keeps the archive out of the repo contents cache, which
    # lives under `--repository_cache`.
    return ctx.repo_metadata(reproducible = False)

grype_db = repository_rule(
    implementation = _grype_db_impl,
    doc = "Fetches the grype database named by GRYPE_DB_URL and GRYPE_DB_SHA256.",
)
