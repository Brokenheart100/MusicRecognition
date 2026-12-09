# Local distribution, install and updates (P4)

Status: **local/preview only and unsigned**. There is no code-signing certificate in this
repository. Builds are explicitly marked unsigned in bundle-manifest.json and in release
manifests. Never describe an unsigned build as signed or production-ready.

This document describes the PowerShell 7 tooling under scripts/release/ for building a
versioned portable bundle, installing it per user, updating it from a release manifest
(with mirror fallback, offline bundle support and rollback), and uninstalling it.

## 1. Files

| Path | Purpose |
| --- | --- |
| scripts/release/build-local-bundle.ps1 | Build/publish a versioned bundle and write bundle-manifest.json with SHA256 for every file. |
| scripts/release/install-local.ps1 | Validate a bundle manifest and install it per user (default %LOCALAPPDATA%\MusicRecognition, or a chosen folder), create launcher, Start Menu shortcut and HKCU uninstall entry. |
| scripts/release/update-local.ps1 | Verify a release manifest, download with retries and mirror fallback, stage, health-check, switch atomically, keep the previous version, support -Rollback and -OfflineBundle. |
| scripts/release/uninstall-local.ps1 | Stop the local stack and remove the app, pointer, launcher, shortcut and uninstall entry; keep or remove data/runtime. |
| scripts/release/launcher.ps1 | Installed launcher (bin/launcher.ps1) that starts or reports the current version. |
| scripts/release/start-local.bundle.ps1 | Packaged start script; becomes scripts/local/start-local.ps1 inside the bundle. |
| scripts/release/lib/release-common.ps1 | Shared helpers: hashing, manifest validation, state, pointer, shortcuts, registry, source download, health checks. |
| scripts/lib/layout.ps1 | Shared path contract for development, bundle and installed entry points: default install/data/runtime roots, installation/repository/runtime layouts, path containment, version and runtime manifest checks. |
| scripts/release/local-release.example.json | Release manifest template for update-local.ps1. Placeholders must be replaced. |
| scripts/release/verify-release-tools.ps1 | Self-contained test harness: SkipBuild builds (including runtime-inclusive metadata), hash-validated install, idempotent reinstall, unsigned -RequireSignature refusal, tamper rejection, mirror-fallback update, rollback, offline update, uninstall with data retention. |
| LICENSES/Audiveris-AGPL-3.0.txt | AGPL source offer and notice for the bundled Audiveris engine. |
| THIRD-PARTY-NOTICES.md | Third-party inventory and known licensing gaps. |

## 2. Prerequisites

- Windows 10/11 x64, PowerShell 7 (pwsh), no administrator rights for install, update or uninstall.
- Build only: .NET 10 SDK (global.json), Node.js 20 or newer plus npm.cmd, and a
  pre-restored MusicRecognition.Web/node_modules unless -RestoreNpm is passed.
- Running the local stack: Docker for PostgreSQL, a staged recognition runtime
  (scripts/setup/bootstrap-local-runtime.ps1) or a bundle built with -IncludeRuntime.
- The build never downloads runtimes or engine files. Stage them first.

## 3. Bundle layout

Build output, for example output/local-release/MusicRecognition-0.1.0-win-x64/ :

```text
MusicRecognition-0.1.0-win-x64/
  bundle-manifest.json      file list, sizes, SHA256, entrypoints, signing, licensing
  VERSION
  app/api/                    published MusicRecognition.Api
  app/worker/                 published MusicRecognition.Worker
  app/agent/                  published MusicRecognition.Agent
  app/web/                    Nuxt production output (node server/index.mjs)
  runtime/                    optional staged engine/python/poppler/font (with -IncludeRuntime)
  source/                     optional AGPL source archive (with -AgplSourceArchive)
  scripts/local/              start-local.ps1 (packaged) and stop-local.ps1
  scripts/release/            install/update/uninstall/launcher plus lib/
  scripts/lib/                shared layout.ps1 used by the release and local scripts
  scripts/setup/              runtime and engine provisioning scripts
  scripts/runtime/            adapter sources and runtime helpers
  docs/local-distribution.md
  THIRD-PARTY-NOTICES.md
  LICENSES/
```

Installed layout (default InstallRoot = %LOCALAPPDATA%\\MusicRecognition):

```text
%LOCALAPPDATA%\\MusicRecognition\\
  app/state.json              { current, previous, installedAt, signingStatus, ... }
  app/current                 junction to app/<current version>
  app/<version>/              one directory per installed version
  app/.install-* / .update-*  staging directories, removed automatically
  bin/launcher.ps1            launcher copied from the bundle
  bin/uninstall-local.ps1     uninstaller referenced by the HKCU entry
  bin/lib/release-common.ps1
  bin/lib/layout.ps1
  local/                      user data and logs (kept by default on uninstall)
  runtime/                    recognition runtime (kept by default on uninstall)
```

The launcher, install/update/uninstall and both packaged start/stop scripts resolve these paths through scripts/lib/layout.ps1. The default and custom InstallRoot outputs are unchanged; state.json keeps its existing schemaVersion, product, current, previous, installedAt, installRoot and signingStatus fields. installRoot is diagnostic only: the launcher uses the -InstallRoot value or the detected root and never treats the recorded path as authoritative.

Installing also writes:

- Start Menu shortcut %APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\MusicRecognition.lnk,
  targeting pwsh -File <InstallRoot>\\bin\\launcher.ps1.
- HKCU uninstall entry HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\MusicRecognition,
  with UninstallString pwsh -File <InstallRoot>\\bin\\uninstall-local.ps1 -InstallRoot <InstallRoot>.

## 4. Build a bundle

Normal build (publishes API/Worker/Agent, builds Nuxt, copies scripts and notices):

```powershell
pwsh -File scripts/release/build-local-bundle.ps1 -Version 0.1.0
```

Full local release with runtime, AGPL source archive, zip and release manifest:

```powershell
pwsh -File scripts/release/build-local-bundle.ps1 -Version 0.1.0 -IncludeRuntime `
  -AgplSourceArchive D:/downloads/audiveris-5.11.0-source.zip -Zip -Force `
  -ReleaseUrl https://downloads.example.com/MusicRecognition-0.1.0-win-x64.zip `
  -ReleaseMirrors https://mirror.example.com/MusicRecognition-0.1.0-win-x64.zip `
  -MinVersion 0.1.0 -Notes "Local preview"
```

Outputs:

- <OutputRoot>/MusicRecognition-<Version>-win-x64/ bundle directory;
- <OutputRoot>/MusicRecognition-<Version>-win-x64.zip only with -Zip;
- <OutputRoot>/MusicRecognition-<Version>-win-x64-release.json only with -Zip (the
  release manifest consumed by update-local.ps1; url/mirrors come from -ReleaseUrl/-ReleaseMirrors).

Default OutputRoot is output/local-release, default StagingRoot is <OutputRoot>/staging,
default RuntimeRoot is %LOCALAPPDATA%\\MusicRecognition\\runtime.

Deterministic packaging test without rebuilding the application (pre-populate
StagingRoot/app/{api,worker,agent,web}, then):

```powershell
pwsh -File scripts/release/build-local-bundle.ps1 -Version 0.1.0 -SkipBuild `
  -OutputRoot $env:TEMP\\mr-bundle -StagingRoot $env:TEMP\\mr-staging -Force -Zip `
  -ReleaseUrl $env:TEMP\\mr-bundle\\MusicRecognition-0.1.0-win-x64.zip
```

-SkipBuild requires app/api/MusicRecognition.Api.dll, app/worker/MusicRecognition.Worker.dll,
app/agent/MusicRecognition.Agent.dll and app/web/server/index.mjs in the staging tree. It
never downloads anything. The build fails with PREREQUISITE_MISSING when a required input
(project, web config, script, doc, notice, LICENSES directory, staged output) is absent.

Signing is optional and currently unavailable (no certificate):

```powershell
# only with a real PFX and signtool.exe from the Windows SDK
pwsh -File scripts/release/build-local-bundle.ps1 -Version 0.1.0 -Sign `
  -SignCertificate D:/secrets/local-signing.pfx
# password via prompt-free env var MUSICRECOGNITION_SIGNING_PASSWORD
```

Without -Sign the manifest records signing.status = unsigned and the script prints an
explicit warning. Signed builds verify Authenticode after signing and record each file.

## 5. Install per user (no admin)

```powershell
pwsh -File scripts/release/install-local.ps1 -BundlePath output/local-release/MusicRecognition-0.1.0-win-x64
# choose another folder interactively (Enter accepts the default; -Browse opens a picker):
pwsh -File scripts/release/install-local.ps1 -BundlePath <bundle-or-zip> -Browse
# test override and start immediately:
pwsh -File scripts/release/install-local.ps1 -BundlePath <bundle-or-zip> -InstallRoot D:/tmp/mr-install `
  -StartMenuRoot D:/tmp/mr-menu -UninstallRegistryRoot HKCU:\\Software\\MusicRecognitionTest
```

Behavior:

- The install root defaults to %LOCALAPPDATA%\MusicRecognition. In an interactive terminal
  the installer asks once: press Enter for the default, or type another folder. -Browse opens
  a folder picker. -InstallRoot skips the prompt; -Quiet, redirected stdin, or a non-interactive
  host also skip it and use the default.
- The bundle manifest is validated (all sizes and SHA256 hashes, no undeclared files)
  **before** anything is written into the install root.
- Files are copied to app/.install-<guid>, validated again, then moved to app/<version>.
- A health check runs before the current pointer changes. It defaults to the bundled
  scripts/local/start-local.ps1 -ValidateOnly -SkipRuntimeCheck -SkipCommandCheck; override
  with -HealthCheckCommand where %BUNDLE_ROOT% is replaced by the staged directory.
- State is written first (app/state.json), then the app/current junction is switched. installRoot remains diagnostic metadata; it is not used to resolve the active version.
- Re-running the same bundle is idempotent (same manifest hash reuses the directory).
  A different bundle with the same version requires -Force.
- -RequireSignature refuses unsigned bundles.
- Services are not started unless -Start is passed (this invokes bin/launcher.ps1).
- The script refuses to install to a drive root; everything is written under InstallRoot,
  the Start Menu root and the HKCU uninstall root only.

## 6. Starting, stopping and status

```powershell
pwsh -File "$env:LOCALAPPDATA\\MusicRecognition\\bin\\launcher.ps1"            # start current version
pwsh -File "$env:LOCALAPPDATA\\MusicRecognition\\bin\\launcher.ps1" -Status     # versions, run state, URL
pwsh -File "$env:LOCALAPPDATA\\MusicRecognition\\bin\\launcher.ps1" -NoStart    # same as -Status
pwsh -File "$env:LOCALAPPDATA\\MusicRecognition\\bin\\launcher.ps1" -Open       # start then open web UI
# stop: use the packaged stop script of the active version
pwsh -File "$env:LOCALAPPDATA\\MusicRecognition\\app\\current\\scripts\\local\\stop-local.ps1" `
  -DataRoot "$env:LOCALAPPDATA\\MusicRecognition\\local"
```

The launcher reads app/state.json, repairs the app/current junction if missing, rejects
path traversal in the version string, and passes -DataRoot/-RuntimeRoot to the packaged
start script. The packaged start script uses the same local-run.json state schema as
scripts/local/start-local.ps1, so scripts/local/stop-local.ps1 also works against it.

If you installed under a custom root, pass the same `-InstallRoot` to update-local.ps1 and uninstall-local.ps1, and replace `$env:LOCALAPPDATA\MusicRecognition` in the launcher and stop commands above with that root.

## 7. Update flow, mirrors, offline and rollback

Release manifest fields (see local-release.example.json): schemaVersion, product,
platform, version, minVersion, url, mirrors[], sha256, size, fileName, notes, engine,
signing. version/minVersion must be MAJOR.MINOR.PATCH; size must be positive; http://
sources are refused (https://, local drive path, UNC path and file:// are accepted).

```powershell
# online update: url first, then mirrors in order, 3 attempts each by default
pwsh -File scripts/release/update-local.ps1 -ManifestPath D:/release/MusicRecognition-0.1.1-win-x64-release.json

# offline update from a zip on disk; still verified against the manifest sha256/size
pwsh -File scripts/release/update-local.ps1 -ManifestPath D:/release/release.json `
  -OfflineBundle D:/release/MusicRecognition-0.1.1-win-x64.zip

# through an explicit proxy (HTTPS only)
pwsh -File scripts/release/update-local.ps1 -ManifestPath https://.../release.json -Proxy http://127.0.0.1:7890

# restore the previous version
pwsh -File scripts/release/update-local.ps1 -Rollback
```

Order of checks: manifest parse and minVersion/downgrade policy, download with retry and
mirror fallback, size and SHA256 verification, zip safety, bundle-manifest validation of
every file, version match between release and bundle manifests, optional signature check,
staging under app/.update-<guid>, health check, state write, atomic junction switch,
registration refresh. The previous version directory is kept and recorded in
state.previous; -Rollback validates and health-checks it before switching back.
The current version is never deleted before the new one is verified and switched.

Notes:

- An already installed version is a no-op (status upToDate) unless -Force.
- Downgrades require -Force; -Rollback is the supported rollback path.
- minVersion is enforced against the installed version; a too-old install must be
  reinstalled from a full bundle.
- The updater does not start services after switching; use the launcher.

## 8. Uninstall

```powershell
# stop the stack, remove app/bin/current/shortcut/uninstall entry; keep data and runtime
pwsh -File scripts/release/uninstall-local.ps1

# remove everything under the install root (app, local data, runtime)
pwsh -File scripts/release/uninstall-local.ps1 -RemoveData -RemoveRuntime

# test roots
pwsh -File scripts/release/uninstall-local.ps1 -InstallRoot D:/tmp/mr-install `
  -StartMenuRoot D:/tmp/mr-menu -UninstallRegistryRoot HKCU:\\Software\\MusicRecognitionTest
```

Defaults keep user data (local/) and the recognition runtime (runtime/); the result JSON
and console output state what was kept. The uninstaller stops services only through the
installed scripts/local/stop-local.ps1 (passing -DataRoot), never by killing arbitrary
processes. It removes only known paths: app/current, app/<version> and staging
directories matching the expected pattern, bin/, one known state file, the Start Menu
shortcut and the one HKCU key. Unexpected directories are left in place with a warning.
Path containment is checked before every recursive delete.

## 9. Security boundaries

- Per-user: no elevation, no machine-wide writes, no services, no firewall or PATH
  changes, no driver installation. Installation targets are InstallRoot, the Start Menu
  root and the HKCU uninstall root.
- Trust model: the release manifest is the root of the update trust chain. It must be
  delivered over HTTPS (or be a local file you control); it pins the zip size and
  SHA256. The zip embeds bundle-manifest.json, which pins every installed file. Both are
  verified before staging; any mismatch aborts with a typed error code.
- No plain HTTP package sources; only https://, local drive paths, UNC paths and file://.
- Zip extraction rejects absolute/escaping paths and links before writing.
- The current pointer is a junction under the install root; switching writes state first
  and then replaces the junction, so a failed switch leaves the previous version usable.
- Unsigned builds: hashes protect integrity against corruption and naive tampering, but
  they do **not** establish publisher identity. Without a code-signing certificate there
  is no Authenticode trust, SmartScreen reputation, or protection against a compromised
  release host. Treat unsigned bundles as incomplete for real distribution.
- Signing is opt-in (-Sign -SignCertificate) and verified with signtool/Authenticode.
  -RequireSignature on install/update enforces signed artifacts. The current repository
  has no certificate, so this path is documented but blocked.
- Secrets: signing passwords must come from -SignPassword or the
  MUSICRECOGNITION_SIGNING_PASSWORD environment variable, never from committed files.
- Logs and data stay under <InstallRoot>/local. The bundle does not ship user data.

## 10. AGPL and third-party obligations

Audiveris 5.11.0 is AGPL-3.0-only and is redistributed unmodified when -IncludeRuntime
is used. Every such release must:

1. keep the AGPL notice (LICENSES/Audiveris-AGPL-3.0.txt) and the full license text
   (LICENSES/AGPL-3.0.txt) with the engine;
2. provide the complete corresponding source (upstream tag 5.11.0, plus any local
   modifications) to recipients, or a written offer valid for at least three years;
3. keep the upstream engine manifest pinned: scripts/setup/audiveris-engine.json records
   version 5.11.0 and the MSI SHA256; bundle-manifest.json records the engine manifest hash;
4. not present AGPL code as proprietary.

Use -AgplSourceArchive <zip> with -IncludeRuntime so the source archive ships under
source/ in the bundle; the bundle manifest records its SHA256 and size. Building with
-IncludeRuntime but no source archive prints an explicit AGPL warning.

The repository currently has no license for its own code (no root LICENSE file). The
staged runtime includes the Windows Segoe UI Symbol font, which must not be redistributed.
The bundle carries official AGPL/GPL/LGPL/Apache/PSF/OFL texts and a component inventory
(THIRD-PARTY-NOTICES.md), but Poppler's native DLLs, the 55 Audiveris JARs and npm
licenses are not fully audited, and the distributor contact for the written offer is not
recorded. Resolve these before a public release.

## 11. Remote engine manifest and pinned digests

The engine version and digest are pinned in two places: scripts/setup/audiveris-engine.json
(version, MSI url, MSI SHA256, required files) and the generated bundle-manifest.json
(engine object plus the SHA256 of the runtime.json that was staged). Release manifests
also carry an engine object with version/manifestUrl/manifestSha256 for diagnostics; bundle
builds still consume the local audiveris-engine.json.

A remote engine manifest is optional and never refreshed implicitly. The operator pins
both the HTTPS URL and its 64-hex SHA256 out of band; resolve-engine-manifest.ps1 only
accepts HTTPS, downloads at most 1 MiB with three retries, verifies the pinned digest
before parsing, validates schemaVersion/engine/platform/source (HTTPS URL, MSI SHA256
and size) and mirrors (HTTPS), and caches the verified file under
LOCALAPPDATA\MusicRecognition\cache\engine-manifests. A checksum or schema failure is
fatal and is not retried. bootstrap-local-runtime.ps1 accepts -EngineManifestUrl,
-EngineManifestSha256 and -ExpectedEngineVersion, and the P3 local engine API accepts the
same values through LocalHost__EngineManifestUrl/EngineManifestSha256/ExpectedEngineVersion.
The resolved manifest still feeds the same pinned MSI verification; a remote manifest can
change where the pinned MSI is fetched from, but not which digest is trusted.

Not implemented: implicit manifest refresh, a background updater, and delta engine
packages. Full application updates remain the only update path.

## 12. Verification and testing

```powershell
pwsh -File scripts/release/verify-release-tools.ps1
```

The harness creates temp directories under $env:TEMP, uses a synthetic staging tree,
and currently verifies 15 checks: clear failure when staging is missing; two bundles
built with -SkipBuild plus zip and release manifests; runtime-inclusive bundle metadata
(synthetic runtime: file count, byte total, runtime.json hash); install with hash
validation, state, junction, launcher, shortcut and HKCU entry; idempotent reinstall;
unsigned -RequireSignature refusal; tamper rejection with nothing installed; update with
a dead primary URL and a local mirror; manual rollback; offline update from -OfflineBundle
with unreachable URLs; automatic rollback when the new version fails to start; uninstall
with data and runtime retention; forced data/runtime cleanup.
It cleans up its temp root, prints PASS/FAIL per check plus result objects, and exits 0
only when every check passed. On 2026-12-08 the P6 layout pass ran it on
PowerShell 7.7.0 and it passed 15/15 checks in 191 seconds with a synthetic staging tree,
including the launcher automatic-rollback check.

Not exercised by this harness: a real `dotnet publish`/Nuxt build (the harness uses
-SkipBuild), -IncludeRuntime against the full multi-GB staged runtime (only a two-file
synthetic runtime is used), signed bundles (no certificate exists), -Start service
launch, and any check that needs Docker, PostgreSQL or a real recognition task.

Separately from the harness, a real 0.1.0 build was produced with `dotnet publish` and
`nuxt build`, installed into a temporary per-user root, checked with
`bin/launcher.ps1 -Status` (current 0.1.0, run status ready, unsigned), and uninstalled
with `-RemoveData -RemoveRuntime`. After the P5 hardening pass the same real build path produced 764 files and 55,869,601 bytes (zip 19,642,947 bytes, SHA256 656d2bfd9bfe80bdd017da8f8b08de521b4a6425843606e660a0a3fe9412cb77, unsigned); that bundle also carries docs/privacy.md and docs/release-signing.md and was installed, checked with launcher -Status and uninstalled. That manual run does not add code-signing, full-runtime
or incremental-update coverage. The remote engine manifest was exercised separately
against a local HTTPS endpoint with the pinned digest: resolution and version acceptance
succeeded, while a wrong digest returned ENGINE_MANIFEST_HASH_MISMATCH, a wrong version
returned ENGINE_MANIFEST_VERSION_MISMATCH and a plain-HTTP URL was rejected.

Manual smoke test commands and expected result codes are also listed in the script
header. All release scripts emit one line starting with MUSICRECOGNITION_RESULT followed
by compressed JSON for machine consumption.

## 13. Privacy, security and signing

- Privacy notes: [docs/privacy.md](../operations/privacy.md) describes local/server data, browser and Agent tokens, retention, redaction and telemetry defaults.
- Signing evaluation: [docs/release-signing.md](../operations/release-signing.md) records the unsigned-build risks, SmartScreen/AV expectations, the Authenticode/Azure Trusted Signing recommendation, timestamp and verification commands.
- Local runner hardening: the local engine API and Nuxt proxy are loopback-only; `start-local.ps1` uses `npm run dev:local` so the Web server binds `127.0.0.1`, not all interfaces. The API adds CSP for `/api` and both API and Web set nosniff, frame denial, same-origin referrer and Permissions-Policy.
- Engine downloads accept HTTPS plus a pinned SHA256 only; managed engine/tool paths must stay under the runtime root; adapter classes are checked against `classSha256`; agent artifacts are limited to five fixed names and checked for size, digest, and JSON/PDF/ZIP magic before completion.

## 14. Known gaps

- No code-signing certificate: builds are unsigned and blocked for signed distribution.
- No project license file for MusicRecognition itself.
- No incremental/delta updates or implicit engine manifest refresh; full zip only.
- Segoe UI Symbol is a Windows system font and must not be redistributed; a runtime bundle
  currently copies it. The full license texts are in the bundle's LICENSES/ directory, but
  Poppler native DLLs, Audiveris JARs and npm dependencies still need a complete audit.
- Health check defaults to bundle-script validation plus entrypoint checks; it does not
  start services or run a real recognition task.
- No automatic service start on login; use -Start or the Start Menu shortcut.
- Docker/PostgreSQL image is an external prerequisite and is not bundled.
- The repository-level CI does not yet build or test these release scripts.

