# Third-party notices and license inventory

Applies to: the private MusicRecognition repository and P4 local distribution (Windows x64).
Last updated: 2026-12-29.

This file is an engineering inventory, not legal advice. It lists the third-party
components a P4 bundle may contain, their licenses, whether they are shipped, where
their source and license texts can be obtained, and what the project changed (usually
nothing). Full license texts are in `LICENSES/`. Nothing here grants a license to
MusicRecognition's own code.

## 1. Project license status (blocker)

This repository contains no root `LICENSE`/`COPYING` file and declares no license for
its own code. The built applications (`app/api`, `app/worker`, `app/agent`, `app/web`),
the Audiveris `ExportNotes` adapter (`scripts/runtime/recognition/ExportNotes.java`, compiled to
`runtime/adapter/classes`) and the project scripts are therefore unlicensed. Do not
redistribute them beyond the intended recipients until the owner adds a license or a
written grant. The third-party licenses below do not cover project code. No root
LICENSE file was created by this inventory change.

## 2. What a P4 bundle contains

`scripts/release/build-local-bundle.ps1` always copies `THIRD-PARTY-NOTICES.md` and the
whole `LICENSES/` directory into the bundle. Optional content:

| Build option | Extra content |
| --- | --- |
| default | `app/{api,worker,agent,web}`, `scripts/`, `docs/`, this notice, `LICENSES/` |
| `-IncludeRuntime` | full staged runtime at `bundle/runtime` (Audiveris 5.11.0 with nested OpenJDK, adapter classes, Python venv, Poppler, `fonts/seguisym.ttf`) |
| `-AgplSourceArchive <archive>` | source archive under `bundle/source/` |

The recorded validation bundle
`output/validation/p4-bundle-final/MusicRecognition-0.1.0-win-x64` has
`runtime.included = false` (`Runtime was not included. Pass -IncludeRuntime to ship the
staged runtime.`) and `licensing.agplSourceIncluded = false`. The build script warns that
a bundle containing the engine but no source archive is not AGPL compliant.
Distributions built with `-IncludeRuntime` must also pass `-AgplSourceArchive` (or make an
equivalent written offer) and must remove the Windows system font described in section 10.

## 3. Component inventory

| Component | Version | License | Shipped in a P4 bundle | Source / license text | Modifications |
| --- | --- | --- | --- | --- | --- |
| Audiveris engine | 5.11.0 (windowsConsole-x86_64) | AGPL-3.0-only | with `-IncludeRuntime` (nested in engine) | https://github.com/Audiveris/audiveris/tree/5.11.0 ; `LICENSES/AGPL-3.0.txt` | none (unmodified MSI payload) |
| OpenJDK runtime (Azul Zulu) | 25.0.3, Zulu25.34+17-CRaC-CA | GPL-2.0-only WITH Classpath-exception-2.0 | with `-IncludeRuntime` (nested in engine as `runtime/bin/java.exe`) | https://raw.githubusercontent.com/openjdk/jdk/master/LICENSE ; https://openjdk.org/legal/gplv2+ce.html ; `LICENSES/GPL-2.0-with-Classpath-Exception.txt` | none |
| Audiveris ExportNotes adapter | 1.0.0 | project code, no project license declared | with `-IncludeRuntime` (`runtime/adapter/classes`) | `scripts/runtime/recognition/ExportNotes.java` (sha256 `df0db4baf9924e83ea5e6776713ad3f8d3b55e79154a6abac13b6b311b330d6f`) | built from project source |
| Poppler (`pdftoppm` + DLLs) | 26.07.0 | GPL-2.0-or-later | with `-IncludeRuntime` (`runtime/poppler`) | https://poppler.freedesktop.org/ ; Windows build https://github.com/oschwartz10612/poppler-windows/releases/tag/v26.07.0-0 ; `LICENSES/GPL-2.0.txt` | none |
| CPython | 3.14.7 | PSF-2.0 | only a venv, not a standalone interpreter (see section 7) | https://www.python.org/downloads/release/python-3147/ ; https://docs.python.org/3.14/license.html ; `LICENSES/PSF-2.0.txt` | venv created locally; CPython unmodified |
| pip packages | 22 packages, versions in section 7 | per package (MIT / BSD-3-Clause / Apache-2.0 / PSF-2.0 / MIT-CMU) | with `-IncludeRuntime` (`runtime/python/Lib/site-packages`) | https://pypi.org/ ; `scripts/setup/requirements.txt`, `scripts/setup/requirements-opencv.txt`; texts in each `*.dist-info/licenses/` | none |
| Nuxt web stack | versions in section 8 | per package (mostly MIT, Apache-2.0) | yes, as built/minified `app/web` output | `MusicRecognition.Web/package.json`, `MusicRecognition.Web/package-lock.json`; https://www.npmjs.com/ | built and minified; sources unmodified |
| OpenSheetMusicDisplay | 2.2.1 | BSD-3-Clause (PhonicScore) | yes, inside web JS chunks | https://github.com/opensheetmusicdisplay/opensheetmusicdisplay ; package `LICENSE` on the build host only | minified by the build |
| pdfjs-dist | 6.4.299 | Apache-2.0; bundled Foxit fonts BSD-3-Clause, Liberation fonts GPL-2.0 with font exception | yes, `app/web/public/vendor/pdfjs/6.4.299/` | https://github.com/mozilla/pdf.js ; license files inside the vendor directory (section 8) | copied unmodified by `scripts/prepare-pdfjs.mjs` |
| Bravura music font | upstream OFL-1.1 release | SIL Open Font License 1.1 | referenced by name inside the OSMD bundle; no standalone font file is shipped | https://github.com/steinbergmedia/bravura ; `LICENSES/Bravura-OFL-1.1.txt` | none |
| Segoe UI Symbol | Windows system font | Microsoft proprietary | MUST NOT be redistributed; currently copied from the host to `runtime/fonts/seguisym.ttf` (section 10) | not available for redistribution | copied byte-for-byte by the bootstrap script |
| Audiveris Java libraries | 55 JARs in engine `app/` | mixed (Apache-2.0, AGPL-3.0, MIT, BSD, EPL/LGPL, unverified) | with `-IncludeRuntime` (inside engine directory) | upstream JARs from the Audiveris 5.11.0 release; embedded notices where present (section 11) | none |
| .NET / NuGet packages | versions in section 9 | MIT, Apache-2.0, PostgreSQL License, LGPL-3.0 | yes, as `app/api`, `app/worker`, `app/agent` DLLs (framework-dependent) | `Directory.Packages.props`, each project's `obj/project.assets.json`; https://www.nuget.org/ | none |
| External prerequisites | .NET 10 runtime, Node.js (for the Nuxt server), PostgreSQL/Redis/Docker for self-host | not redistributed | no | official vendor installers or container images | n/a |

## 4. Audiveris (AGPL-3.0)

Binary identity (from `scripts/setup/audiveris-engine.json`):

- MSI: https://github.com/Audiveris/audiveris/releases/download/5.11.0/Audiveris-5.11.0-windowsConsole-x86_64.msi
- SHA-256: `5f1b4e96a12c53c7da426814b76e599363c4181e291855996e0a6878dda95f71`, size 85062430 bytes.
- Installed unchanged into `%LOCALAPPDATA%/MusicRecognition/engines/audiveris/5.11.0`;
  required files `Audiveris.exe`, `runtime/bin/java.exe`, `app/audiveris.jar`.

License text: the complete AGPL-3.0 text is shipped as `LICENSES/AGPL-3.0.txt`, obtained
from https://ftp.gnu.org/gnu/Licenses/agpl-3.0.txt (canonical publication:
https://www.gnu.org/licenses/agpl-3.0.txt). The upstream copy for this release is
https://github.com/Audiveris/audiveris/blob/5.11.0/LICENSE. The shorter
`LICENSES/Audiveris-AGPL-3.0.txt` file is the component notice and source-offer pointer.

Corresponding source and written offer:

- Audiveris 5.11.0 is distributed here as an unmodified upstream binary, so the complete
  corresponding source is the upstream 5.11.0 source tree plus the iText 5 source used by
  the bundled `itextpdf-5.5.13.2.jar` (iText 5 is also AGPL-3.0).
- Recommended path: build the bundle with
  `pwsh -File scripts/release/build-local-bundle.ps1 -Version <v> -IncludeRuntime -AgplSourceArchive <audiveris-5.11.0-source.zip>`
  so the source archive ships in `bundle/source/` and the AGPL source requirement is
  satisfied by the bundle itself.
- Written offer (to be completed by the distributor before publishing a bundle that
  contains the engine): the distributor offers, for at least three years from the date of
  distribution, to give any third party the complete corresponding source for Audiveris
  5.11.0 and the iText 5 code shipped with it, for no more than the cost of physically
  performing the source distribution. Distributor name, postal address or e-mail, and
  release page URL must be filled in here; none is currently declared in this repository.
  If the bundle contains `source/`, the recipient can also use that archive directly.

Obligations that come with shipping the engine: keep the license and notices, make the
corresponding source available as above, do not impose additional restrictions on the
AGPL-covered code, and do not present the combined distribution as proprietary-only.
AGPL-3.0 section 13 additionally requires offering the source to users who interact with
a modified version over a network. The project uses the engine as an unmodified local
command-line tool.

Adapter and combined-work risk: the project's adapter (section 3) links against the
Audiveris JARs at runtime and is loaded into the engine Java process. If it is treated as
a combined work with Audiveris, the AGPL may extend to the adapter, and distributing it
would require a compatible license. Because the repository declares no license for its own
code, this is unresolved and must be settled before public distribution.

## 5. OpenJDK runtime (bundled inside the Audiveris engine)

The engine ships its own Java runtime at
`runtime/engines/audiveris/5.11.0/runtime/bin/java.exe`. Probe results:
`java.runtime.name = OpenJDK Runtime Environment`, `java.runtime.version = 25.0.3+9-LTS`,
`java.vendor = Azul Systems, Inc.`, `java.vendor.version = Zulu25.34+17-CRaC-CA`;
`runtime/release` has `JAVA_VERSION=25.0.3`. It is Azul Zulu OpenJDK 25.0.3, licensed
under GPL-2.0-only WITH Classpath-exception-2.0. The text is shipped as
`LICENSES/GPL-2.0-with-Classpath-Exception.txt` (OpenJDK repository LICENSE, same terms
as https://openjdk.org/legal/gplv2+ce.html). The engine also retains the runtime's own
`legal/` directory (`LICENSE`, `ASSEMBLY_EXCEPTION`, `ADDITIONAL_LICENSE_INFO`, and
third-party notices for java.base, java.desktop, etc.); do not delete it when repackaging.
No modifications were made to the runtime.

## 6. Poppler 26.07.0 (`pdftoppm`)

Provisioned by `scripts/setup/provision-poppler.ps1` from
https://github.com/oschwartz10612/poppler-windows/releases/download/v26.07.0-0/Release-26.07.0-0.zip
(SHA-256 `a711b0563b06edc488583d28198b6734c5a494afbbd1b9d87d3d2866062fb7e2`).
`pdftoppm -v` reports version 26.07.0, Copyright 2005-2026 The Poppler Developers and
1996-2011, 2022 Glyph & Cog. Poppler is GPL-2.0-or-later; the text is shipped as
`LICENSES/GPL-2.0.txt`. The project invokes `pdftoppm` as an external process and makes no
modifications.

GPL source: corresponding source for Poppler 26.07.0 is published at
https://poppler.freedesktop.org/releases.html and the Windows build scripts/patches at the
poppler-windows release tag above. A distributor of the staged runtime must be able to
provide that source (or a written offer) together with the binaries.

Gap: the staged `runtime/poppler` tree contains only `bin/` (134 EXE/DLL entries) and no
upstream `COPYING`, `LICENSE` or `README` files; the provisioned archive's license files are
not copied. The `bin` directory also bundles many third-party native libraries whose
licenses are not enumerated here, for example GTK/GLib/GIO/Cairo/pixman, ICU, freetype,
fontconfig, OpenSSL/libcrypto, libcurl, krb5, libpng, libjpeg-turbo, libtiff, OpenJPEG,
lcms2, expat, zlib, zstd, xz, bzip2, pcre2, Lerc and the MSVC runtime DLLs. Their license
texts and source offers are not shipped with the staged runtime. Obtain the license
inventory from the poppler-windows release and add the missing texts before public
distribution.

## 7. Python runtime (venv, not standalone)

`runtime/python` is a virtual environment, not an independent CPython distribution:
`pyvenv.cfg` has `home=C:\Users\123\AppData\Local\Programs\Python\Python314`,
`version=3.14.7`, and the directory contains only `Scripts/*` (including `python.exe`,
255200 bytes), `Lib/site-packages` and `pyvenv.cfg`. No `python314.dll` or standard library
is copied, so recipients still need CPython 3.14.7 installed from
https://www.python.org/downloads/release/python-3147/. The official CPython license
(PSF-2.0) is shipped as `LICENSES/PSF-2.0.txt`; its text was taken from the `LICENSE.txt` of
the official python.org 3.14.7 Windows installation
(`C:/Users/123/AppData/Local/Programs/Python/Python314/LICENSE.txt`, lines 73-118) and is
also published at https://docs.python.org/3.14/license.html. If the P4 requirement is a
redistributable standalone interpreter, the current layout does not satisfy it: replace it
with the official embeddable package and ship its `LICENSE.txt`.

pip packages present in the staged venv (22 `dist-info` directories; each retains its
license files under `<package>.dist-info/licenses/`):

| Package | Version | License |
| --- | --- | --- |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| charset-normalizer | 3.5.3 | MIT |
| fonttools | 4.67.0 | MIT |
| h11 | 0.16.0 | MIT |
| httpcore2 | 2.18.0 | BSD-3-Clause |
| httpx2 | 2.18.0 | BSD-3-Clause |
| idna | 3.21 | BSD-3-Clause |
| jiter | 0.19.0 | MIT |
| numpy | 2.3.5 | BSD-3-Clause (NumPy Developers) |
| openai | 3.60.0 | Apache-2.0 |
| opencv-python-headless | 4.13.0.92 | Apache-2.0 |
| pillow | 12.3.0 | MIT-CMU |
| pip | 26.2.1 | MIT |
| pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| pypdf | 6.10.0 | BSD-3-Clause |
| reportlab | 4.4.9 | BSD-3-Clause (ReportLab Inc.) |
| sniffio | 1.3.1 | MIT OR Apache-2.0 |
| truststore | 0.10.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |

Declared install lists: `scripts/setup/requirements.txt` and
`scripts/setup/requirements-opencv.txt` (the staged runtime records the latter).

## 8. Web front end (Nuxt / Node / npm)

Production dependencies from `MusicRecognition.Web/package.json`:

| Package | Version | License |
| --- | --- | --- |
| nuxt | 4.6.2 | MIT |
| vue | 3.5.44 | MIT |
| pinia | 4.1.0 | MIT |
| @pinia/nuxt | 1.0.3 | MIT |
| @tanstack/vue-query | 5.104.5 | MIT |
| @nuxt/ui | 4.12.0 | MIT |
| tailwindcss | 4.3.0 | MIT |
| zod | 4.6.7 | MIT |
| @nuxtjs/i18n | 10.6.0 | MIT |
| @nuxtjs/color-mode | 4.1.0 | MIT |
| @vueuse/core | 15.0.0 | MIT |
| @vueuse/nuxt | 15.0.0 | MIT |
| @iconify-json/lucide | 1.2.98 | ISC (Lucide icon set) |
| opensheetmusicdisplay | 2.2.1 | BSD-3-Clause |
| pdfjs-dist | 6.4.299 | Apache-2.0 |

The full dependency graph, including transitive packages, is pinned by
`MusicRecognition.Web/package-lock.json`; `package.json` lists the direct dependencies.
npm license texts are kept in `node_modules` only on the build host and are not copied into
the bundle, and the shipped Nuxt output is minified. The bundle therefore does not carry a
per-package npm license bundle; this inventory plus the lockfile is the reference, and a
generated licence bundle should be added before public distribution. Build/test tooling
(`@hey-api/openapi-ts` 0.99.0, `@nuxt/eslint` 1.17.0, `@nuxt/hints` 1.1.6,
`@nuxt/test-utils` 4.4.0, `eslint` 10.13.0, `tsx` 4.23.15, `typescript` 5.9.3,
`vue-tsc` 3.3.1) is not part of the runtime output; its licenses are declared in the npm
packages. Node.js itself is not bundled: the Nuxt server `app/web/server/index.mjs`
requires an installed Node.js runtime.

OpenSheetMusicDisplay (OSMD) is used by
`MusicRecognition.Web/app/components/MusicXmlPreview.client.vue`. OSMD 2.2.1 is
BSD-3-Clause (Copyright 2019 PhonicScore) and its minified build contains VexFlow-derived
code (VexFlow upstream is MIT, Copyright 2010 Mohit Muthanna Cheppudira); the VexFlow
license text is not separately shipped. No standalone font files are shipped by OSMD; the
bundle `app/web/public/_nuxt/DwvbWX04.js` references the Bravura music font by name. The
Bravura upstream font is SIL OFL-1.1; the OFL text is shipped as
`LICENSES/Bravura-OFL-1.1.txt` for those references. If a Bravura font file is ever
shipped, keep the OFL text and the Reserved Font Name notice.

pdf.js assets are copied by `scripts/prepare-pdfjs.mjs` to
`app/web/public/vendor/pdfjs/6.4.299/`. pdf.js is Apache-2.0. That directory also contains
the license files for the bundled assets: `standard_fonts/LICENSE_FOXIT` (Foxit core fonts,
BSD-3-Clause, Copyright 2014 PDFium Authors), `standard_fonts/LICENSE_LIBERATION`
(Liberation fonts, Red Hat GPL-2.0 with font-embedding exception - not OFL) and
`wasm/LICENSE_JBIG2`, `wasm/LICENSE_OPENJPEG`, `wasm/LICENSE_PDFJS_JBIG2`,
`wasm/LICENSE_PDFJS_OPENJPEG`, `wasm/LICENSE_PDFJS_QCMS`, `wasm/LICENSE_QCMS`. The QuickJS
evaluator files (`wasm/quickjs-eval.js`, `wasm/quickjs-eval.wasm`) have no separate license
file in that directory and are assumed covered by pdf.js upstream licensing; this is
unverified.

## 9. .NET packages and runtime

Versions from `Directory.Packages.props`; all shipped assemblies are unmodified NuGet
packages. The published applications are framework-dependent (the recorded bundle's
`app/api` has 32 files and no `coreclr.dll`/`hostfxr.dll`/`dotnet.exe`), so the .NET 10
runtime is an external prerequisite and is not redistributed.

| Package | Version | License |
| --- | --- | --- |
| Microsoft.EntityFrameworkCore / .Relational / .Design | 10.0.13 | MIT |
| Microsoft.AspNetCore.OpenApi | 10.0.13 | MIT |
| Npgsql.EntityFrameworkCore.PostgreSQL | 10.0.3 | PostgreSQL License |
| CliWrap | 3.10.5 | MIT |
| TickerQ | 10.4.0 | MIT OR Apache-2.0 |
| TickerQ.Utilities | 10.4.0 | MIT OR Apache-2.0 |
| TickerQ.EntityFrameworkCore | 10.4.0 | MIT OR Apache-2.0 |
| OpenTelemetry.Extensions.Hosting / Instrumentation.Runtime / Exporter.OpenTelemetryProtocol | 1.20.1 | Apache-2.0 |
| OpenTelemetry.Instrumentation.AspNetCore / Instrumentation.Http | 1.20.2 | Apache-2.0 |
| WolverineFx.ServiceDefaults | 7.4.3 | MIT |
| Microsoft.Extensions.Http.Resilience | 10.11.1 | MIT |
| Microsoft.Extensions.ServiceDiscovery | 10.11.0 | MIT |
| Aspire.Hosting.Docker / .JavaScript / .PostgreSQL / .Redis | 13.6.5 | MIT |
| Aspire.StackExchange.Redis.DistributedCaching | 13.6.5 | MIT |
| Riok.Mapperly | 4.3.1 | Apache-2.0 |
| Aspire.Hosting.EntityFrameworkCore | 13.6.5-preview.1.26559.7 | MIT |
| Microsoft.NET.Test.Sdk (tests only) | 18.11.0 | MIT |
| xunit (tests only) | 2.9.3 | Apache-2.0 |

NuGet license texts are not copied into the bundle. The full restore graph, including
transitive packages such as Dapper, Dapper.AOT, Microsoft.Extensions.*, System.* and
Npgsql 10.0.3, is recorded in each project's `obj/project.assets.json`; those packages are
under their own licenses. TickerQ 10.4.0 is dual-licensed under MIT OR Apache-2.0: no LGPL
obligations attach to the current build. The repository intentionally pins 10.4.0 because
10.5.0 and later switched TickerQ to a source-available license requiring a signed
certificate; do not upgrade without obtaining a license from Arcenox.
WolverineFx.ServiceDefaults 7.4.3 and its resolved transitive packages (WolverineFx,
WolverineFx.HealthChecks, WolverineFx.Analyzers 7.4.3; JasperFx 3.38.1) are MIT.

## 10. Fonts

**Segoe UI Symbol (Windows system font) - do not redistribute.**
`scripts/setup/bootstrap-local-runtime.ps1` defaults to copying
`C:/Windows/Fonts/seguisym.ttf` to `runtime/fonts/seguisym.ttf` (2514056 bytes, SHA-256
`a4a35dcc62cd30e1a6c97b695ecef83e59d2b149e3af834f6a49f11851d56b37`). The file is a
proprietary Microsoft Windows font, present only because it was copied from the developer's
own Windows installation. It is not licensed for redistribution. A bundle built with
`-IncludeRuntime` copies the whole runtime tree and therefore would contain
`runtime/fonts/seguisym.ttf`; delete that file (or change the bootstrap to reference the
host copy at run time) before distributing. No license text can be bundled for it.

**Bravura.** SIL OFL-1.1; upstream https://github.com/steinbergmedia/bravura. No standalone
font file is shipped; only the name is referenced inside the OSMD bundle. The OFL text is
shipped as `LICENSES/Bravura-OFL-1.1.txt` (Copyright 2026 Steinberg Media Technologies GmbH,
Reserved Font Name 'Bravura').

**Liberation Sans and Foxit core fonts.** Shipped by pdf.js under
`app/web/public/vendor/pdfjs/6.4.299/standard_fonts/` together with their license files
(see section 8); Liberation fonts are GPL-2.0 with a font-embedding exception, Foxit fonts
are BSD-3-Clause. They remain in place, unmodified.

**Application fonts.** The Nuxt app defines no custom `@font-face` and uses only system
font stacks, so no additional web font is redistributed by project code.

## 11. Audiveris bundled Java libraries

The engine `app/` directory contains 55 JARs. They are part of the unmodified Audiveris
5.11.0 release. Where a JAR embeds license/notice files they are retained in the JAR; no
separate texts are shipped beyond the Audiveris license material. Principal libraries:

| JAR(s) | Version | License | Embedded notice in JAR |
| --- | --- | --- | --- |
| pdfbox, fontbox, pdfbox-io | 3.0.6 | Apache-2.0 | `META-INF/LICENSE`, `META-INF/NOTICE` |
| itextpdf | 5.5.13.2 | AGPL-3.0 | `com/itextpdf/text/{LICENSE.txt,NOTICE.txt,AGPL.txt}` |
| jackson-annotations / -core / -databind | 2.20.x | Apache-2.0 | `META-INF/LICENSE`, `NOTICE` (incl. FastDoubleParser notices) |
| commons-io 2.16.1, commons-lang3 3.18.0, commons-logging 1.3.5, org.apache.commons.io 2.4 | see left | Apache-2.0 | `META-INF/LICENSE(.txt)` / `NOTICE` |
| slf4j-api | 2.0.17 | MIT | `META-INF/LICENSE.txt` |
| jna | 5.14.0 | Apache-2.0 OR LGPL-2.1 | `META-INF/LICENSE` |
| args4j | 2.33 | MIT | `LICENSE` |
| bsaf | 1.9.2 | Apache-2.0 | `COPYING` |
| commonmark | 0.27.0 | BSD-2-Clause | `META-INF/LICENSE.txt` |
| jai-imageio-core, jai-imageio-jpeg2000 | 1.4.0 | BSD-3-Clause (upstream) | license files inside JARs |
| jbig2-imageio | 3.0.4 | Apache-2.0 (upstream) | license file inside JAR |
| tesseract (javacpp preset) | 5.5.2 | Apache-2.0 | none in JAR; upstream declaration |
| leptonica (javacpp preset) | 1.87.0 | BSD-2-Clause | none in JAR; upstream declaration |
| javacpp | 1.5.13 | Apache-2.0 OR GPL-2.0-with-Classpath-Exception | none in JAR; upstream declaration |
| logback-classic / logback-core | 1.4.14 | EPL-1.0 or LGPL-2.1 (dual) | none in JAR |
| jfreechart | 1.5.6 | LGPL-2.1 | none in JAR |
| jgrapht-core | 1.5.2 | LGPL-2.1-or-later | none in JAR |

About 20 further JARs (apfloat, eventbus, github-api, ij, istack-commons-runtime, jama,
javassist, jaxb legacy artifacts, jcip-annotations, jheaps, jsr305, proxymusic, reflections,
jgoodies-*, txw2, angus-activation, jaxb/jakarta artifacts, audiveris.jar itself) carry no
embedded license file in the staged copy. Most are commonly MIT/BSD/Apache-2.0/EPL, but
those licenses have not been individually verified here; treat them as an outstanding audit
item. `audiveris.jar` itself is AGPL-3.0-only (covered by section 4).

## 12. Bundled license texts

| File | Applies to | Source URL |
| --- | --- | --- |
| `LICENSES/AGPL-3.0.txt` | Audiveris 5.11.0, iText 5 | https://ftp.gnu.org/gnu/Licenses/agpl-3.0.txt (canonical: https://www.gnu.org/licenses/agpl-3.0.txt) |
| `LICENSES/GPL-2.0.txt` | Poppler, Liberation fonts, GPL/LGPL native libraries in the Poppler build | https://ftp.gnu.org/gnu/Licenses/gpl-2.0.txt (canonical: https://www.gnu.org/licenses/old-licenses/gpl-2.0.html) |
| `LICENSES/GPL-2.0-with-Classpath-Exception.txt` | Azul Zulu OpenJDK 25.0.3 | https://raw.githubusercontent.com/openjdk/jdk/master/LICENSE ; https://openjdk.org/legal/gplv2+ce.html |
| `LICENSES/Apache-2.0.txt` | pdf.js, openai, OpenCV, PDFBox, Jackson and other Apache-2.0 components | https://www.apache.org/licenses/LICENSE-2.0.txt |
| `LICENSES/PSF-2.0.txt` | CPython 3.14.7 | https://docs.python.org/3.14/license.html (text from the official python.org 3.14.7 Windows `LICENSE.txt`) |
| `LICENSES/Bravura-OFL-1.1.txt` | Bravura music font (OFL-1.1) | https://raw.githubusercontent.com/steinbergmedia/bravura/master/LICENSE.txt |
| `LICENSES/LGPL-3.0.txt` | Legacy text from the removed Hangfire dependency; no current package uses it | https://ftp.gnu.org/gnu/Licenses/lgpl-3.0.txt |
| `LICENSES/GPL-3.0.txt` | GPL-3.0 terms incorporated by the legacy LGPL-3.0 text; unused by current packages | https://ftp.gnu.org/gnu/Licenses/gpl-3.0.txt |
| `LICENSES/Audiveris-AGPL-3.0.txt` | Audiveris component notice and source offer (not the license text) | local notice; upstream https://github.com/Audiveris/audiveris/tree/5.11.0 |

## 13. Known gaps and risks

1. The project declares no license for its own code; this blocks any distribution beyond
   the intended recipients.
2. A release that ships the Audiveris runtime without the corresponding source (or a
   completed written offer) is not AGPL compliant. The recorded validation bundle excludes
   the runtime (`runtime.included = false`), so that specific artifact does not trigger the
   engine obligations; a release built with `-IncludeRuntime` does.
3. The adapter is project code linked against AGPL Audiveris; the combined-work question
   and the missing project license are unresolved.
4. `runtime/fonts/seguisym.ttf` is copied from Windows and must not be redistributed;
   `-IncludeRuntime` currently copies it into the bundle.
5. The Python runtime is a venv that needs a host CPython 3.14.7; it is not the standalone
   runtime the P4 description implies.
6. The staged Poppler runtime carries no upstream license files and bundles many native
   libraries whose licenses and sources are not enumerated; only GPL-2.0 text was added.
7. About 20 of the 55 Audiveris JARs have no embedded license file; a complete dependency
   license audit of the engine is still outstanding.
8. npm license texts are not shipped and the web output is minified; VexFlow's MIT notice
   (code inside OSMD) is not separately shipped.
9. Other NuGet license texts are not shipped; TickerQ 10.4.0's dual MIT OR Apache-2.0
   declaration covers its direct packages, while transitive NuGet dependencies (for
   example NCrontab and FlexLabs.EntityFrameworkCore.Upsert) remain under their own licenses.
10. This file is an engineering inventory, not legal advice. Obtain legal review before
    public or commercial distribution.
11. Release artifacts built before this inventory change still contain the old notices;
    rebuild the bundle so the new `LICENSES/` files are copied by the build script.

## 14. Verification and reproduction

- Runtime identity: `%LOCALAPPDATA%/MusicRecognition/runtime/runtime.json` records engine,
  adapter, Python, Poppler and font versions and hashes; `runtime/engines/audiveris/5.11.0/runtime/release`
  has `JAVA_VERSION=25.0.3`.
- Engine artifact: MSI URL, SHA-256 and size in `scripts/setup/audiveris-engine.json`.
- Adapter: source and artifact hashes in `scripts/setup/audiveris-adapter.json`.
- Poppler: download URL, SHA-256 and destination logic in
  `scripts/setup/provision-poppler.ps1`.
- Python packages: `scripts/setup/requirements*.txt` and the staged
  `runtime/python/Lib/site-packages/*.dist-info` metadata.
- npm packages: `MusicRecognition.Web/package.json` and `package-lock.json`.
- .NET packages: `Directory.Packages.props` and `obj/project.assets.json`.
- Bundle: rebuild with `pwsh -File scripts/release/build-local-bundle.ps1` (add
  `-IncludeRuntime -AgplSourceArchive <archive>` when shipping the runtime); the script
  copies this file and the whole `LICENSES/` directory automatically.

## 15. Requests

Source and license requests for a distributed bundle must go to the distributor named in
the release. No distributor contact address is currently recorded in this repository; add
it here (and in the written offer in section 4) before distributing a bundle containing
the Audiveris engine.

---

This document is provided for informational purposes and is not legal advice.