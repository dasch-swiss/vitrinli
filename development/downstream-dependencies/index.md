# Downstream Dependencies

This page documents which runtime packages the `daschswiss/sipi` Docker image provides and why, so downstream consumers don't need to rediscover this.

## Vitrinli's Bundled Lua Scripts

The Lua scripts shipped with Vitrinli (`sipi.config.lua`, `sipi.init.lua`, `send_response.lua`) have **no system tool dependencies**. They use only Vitrinli's built-in Lua API (`server.http()`, `server.decode_jwt()`, `server.parse_mimetype()`, etc.) — no `io.popen()` or `os.execute()` calls.

## Runtime Image Contents

The `daschswiss/sipi` image is `gcr.io/distroless/base-nossl-debian12` plus the layers in `src/BUILD.bazel`:

| Content                                  | Required by                       | How it's used                                                                                                                                                                                  |
| ---------------------------------------- | --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| glibc                                    | all binaries                      | The only shared libraries `/sbin/sipi`, `ffmpeg` and `ffprobe` load are glibc and libgcc.                                                                                                      |
| `ca-certificates`                        | sipi binary                       | Trust store at `/etc/ssl/certs/ca-certificates.crt` (`SSL_CERT_FILE`) for outbound HTTPS. sipi links OpenSSL and libcurl statically.                                                           |
| `tzdata`                                 | system                            | Timezone support (`TZ=Europe/Zurich`)                                                                                                                                                          |
| `tini`                                   | image entrypoint                  | PID 1: signal forwarding and zombie reaping                                                                                                                                                    |
| `LC_ALL=C.UTF-8` (env)                   | sipi binary                       | UTF-8 byte handling for exiv2 metadata, Lua string functions, `std::locale()`. Built into glibc, no separate `locales` package.                                                                |
| `ffmpeg`, `ffprobe` (static, `/usr/bin`) | dsp-ingest (`MovingImageService`) | `ffprobe` for video metadata (dimensions, duration, FPS). dsp-ingest runs `docker run --entrypoint ffprobe daschswiss/knora-sipi:...` in local dev, or calls `ffprobe` directly in production. |

libmagic's `magic.mgc` database is compiled into the binary (`bazel/magic_database.bzl`), so no `file`/`libmagic1` package is needed.

**Not in the image:** `curl`, `openssl` (binary or `libssl3`), a shell, coreutils. Probe health with `/sbin/sipi health --port 1024`. A downstream image that needs one of these installs it in its own layer.

## Downstream Consumers

| Consumer                                  | Image                                                                        | What it uses from sipi container                                                                                                                        |
| ----------------------------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `knora-sipi` (dsp-api `sipi/` subproject) | `daschswiss/knora-sipi` (base: `daschswiss/sipi`)                            | Lua scripts + sipi HTTP server. Healthcheck is `/sbin/sipi health`; uses no system tools from the image.                                                |
| dsp-ingest (`SipiClientLive`)             | `daschswiss/knora-sipi` (via `docker run` in local dev)                      | sipi CLI (`sipi query`, `sipi convert ... --format ... --topleft`). Migration to the verb-noun surface tracked in DEV-6541 (cross-repo paired release). |
| dsp-ingest (`MovingImageService`)         | `daschswiss/knora-sipi` (via `docker run --entrypoint ffprobe` in local dev) | `ffprobe` for video metadata extraction (static build in the image).                                                                                    |
| dsp-tools                                 | `daschswiss/knora-sipi` (via Docker Compose)                                 | HTTP API only (port 1024). No direct tool dependencies on container internals.                                                                          |
| fileidentification                        | none                                                                         | No dependency on sipi. Standalone tool with its own ffmpeg/imagemagick/libreoffice.                                                                     |
