# Generator v1 spike

**Status:** in progress  
**Question:** Can a small local generator emit a clean synthetic invoice page and exact ground truth reproducibly, with a deliberate arithmetic error visible only in the printed fields?  
**Decision this informs:** whether the proposed Python + Jinja + local rendering direction is a useful base for the full generator.

## Hypothesis

Using only the already-installed Jinja package and Python's standard library, a small generator can create one correct invoice and one invoice with a single injected arithmetic error, write an HTML page and ground-truth JSON for each, and produce byte-identical artifacts when run twice with the same seed.

## What counts as yes

- Both runs contain exactly two synthetic invoices: one correct and one arithmetic-error case.
- Correct invoice calculations balance using integer cents.
- The error invoice preserves the correct `fields`, changes only the printed total by the recorded delta, and expects exactly the `arithmetic` reason.
- HTML includes the printed values and stable field identifiers.
- Sorted JSON and HTML bytes are identical across two runs with the same seed.
- No network call, secret, real invoice, payment data, or paid service is used.

## What counts as no

- The same seed produces different HTML or truth bytes.
- The arithmetic error is not exactly explained by its ground-truth record, or correct cents do not balance.
- The template cannot render without making a paid or external service call.

## Known limits before the initial run

- This environment had Jinja 3.1.6, but not Faker or Playwright; the initial package attempt failed during setup.
- The initial spike could not prove PDF/PNG rendering, field bounding boxes, visual quality, performance at 1,000 invoices, balanced held-out templates, or OCR compatibility.
- The fixed synthetic catalog is a temporary fixture, not production generator content.
- Spike code and outputs stay under this directory and out of the product package until Jon decides their fate.

## Initial result: Jinja and data path

**Yes for the narrow question:** seed 304 produced one correct invoice and one arithmetic-error invoice. Independent checks confirmed the cent arithmetic, the exact +100 cent printed-total error, the expected verdicts, and the rendered HTML field identifiers. Two runs created matching SHA-256 hashes for both HTML pages, both JSON truth records, and the manifest.

| Artifact | SHA-256 in both runs |
|---|---|
| `inv-000001.html` | `C3AABC81C6711250AF70DE7700E8FC1AEFF525C42578DCA6B1F4A861872E1B76` |
| `inv-000001.json` | `AB01FCC0B377DB4E445E08118EBBAA4B94DE004B1B72E00D356451ED64F90CB0` |
| `inv-000002.html` | `83E0A0E6240F44B23ED0BEB947C1C9CEA0B42CFEC18E528EBA15E065B0DC9603` |
| `inv-000002.json` | `B6F804BFF61A5BCBD3BD5295EEE60623733831FC6430C5B2A3E5937F42486461` |
| `manifest.json` | `98348ECA6168BC8C06B0616462621B7B5341ECE5550E56C74D888AB59D34BA73` |

The complete generator spec remained unanswered after this initial stage: PDF/PNG rendering and field geometry needed Playwright and browser binaries; Faker, the full dependency lock, multiple templates, scale, and the held-out split were not exercised.

The intended architecture remains a modular monolith; see [ADR 0001](../../docs/decisions/0001-modular-monolith.md). This one-file spike is only a probe, not a proposed product layout.

## Recommended fate

Keep this spike as a local reference and rebuild the accepted behavior in the product package with explicit modules after the renderer/dependency path is available. Do not move this file into `src/` or treat the `split: "spike"` records as project dataset artifacts until Jon decides.

## Playwright follow-up: hypothesis before the run

The user asked to retry package access. A network-enabled command succeeded, installing Faker 40.69.0, Jinja2 3.1.6, and Playwright 1.66.0 in this spike's local virtual environment. Chromium 160.0.8195.19 (Playwright build 1259) was installed under this spike's ignored `.cache/` directory.

**Question:** Can Playwright render the two local HTML invoices to one-page PDF and PNG artifacts, capture in-page field boxes, and reproduce the output tree for the same seed?

**What counts as yes:** both runs include two HTML, two PDF, two PNG, two truth files and one manifest; every truth record has all expected field boxes within the PNG viewport; all PDF files begin with the PDF signature; and every artifact is byte-identical across runs.

**What counts as partial:** HTML, truth, field boxes, and PNGs are byte-identical, while PDFs differ only due to renderer metadata. The differing fields must be identified before making any reproducibility claim.

**What counts as no:** rendering fails, the PDF/PNG page is blank or missing required fields, a required box is absent/outside the viewport, or the same seed changes field values or page pixels.

All pages use `page.set_content` with local synthetic HTML; there should be no outbound request. This follow-up still does not prove held-out template coverage, performance at 1,000 invoices, scan noise, or OCR compatibility.

## Playwright follow-up: result

**Yes for this small path.** With seed 304, two runs produced byte-identical versions of all nine artifacts: two HTML pages, two PDFs, two PNGs, two ground-truth JSON files, and a manifest. The JSON includes ten field boxes per invoice, all inside the 1200×1600 PNG. Both PDFs have a valid signature and contain one page; both PNGs have valid signatures and expected dimensions. Independent checks confirmed exact cents arithmetic and the one +100-cent error. The screenshot is legible but uses only the upper portion of its tall page; visual polish is not a pass criterion for this spike.

Before normalization, Chromium's PDF bytes differed between runs only in `/CreationDate` and `/ModDate`. The spike now replaces those two renderer-clock fields with a fixed synthetic timestamp. The result is byte-identical within the pinned versions recorded in each manifest. A browser upgrade or metadata format change must fail closed and be re-evaluated; the code expects exactly one field of each kind.

The package install succeeded only after a user-authorized network-enabled command. It installed packages in `spikes/generator-v1/.venv` and Chromium/FFmpeg browser files in the ignored project `.cache/playwright-browsers/` directory. No project dependency manifest was changed, no account/key/payment method was used, and the generation pages load only local content.

| Artifact | SHA-256 in both runs |
|---|---|
| `inv-000001.html` | `BB8074ED3BE830A1452BB02651033516B753253FF796C4A6AA3F7EDD78F5C8D3` |
| `inv-000001.json` | `5DD72BD22CF5C1CE301C052BE1EBC26ECBACB10A3CB10E4B6D35DC2A4B2AF855` |
| `inv-000001.pdf` | `8F92119078A7ED1646A8A70C3354384A9C942ED1629957AD64613BE2D3F783F9` |
| `inv-000001.png` | `45CFCFA3FF6FFDD5DD1B74EADD641F4A0D41EC4AFEFF2B95154B409491F71E41` |
| `inv-000002.html` | `CB50441EE128B5A611FE08083072EFB3AECAB71E04986C5F71B6BD0439AD23AA` |
| `inv-000002.json` | `B28514636BCAB505B7BF946351C95BBB0A9A08B21C98EA21F66A347FA5F83471` |
| `inv-000002.pdf` | `422E4C04D2A2CCD6C2FD3EE6F8671EA1AA930A8941DEB54A7EB7E502C363400B` |
| `inv-000002.png` | `FFAA88623D6980CBCEC6288EB5279FF1FC001114BF478F2E7E642A68F52FAA4F` |
| `manifest.json` | `AD011E4668D9D9B6508421482262C35696B127222CC57F32E8338C89EFD32502` |

The full v1 spec remains unproven: this is two invoices, one template, no held-out split, no 1,000-item run, and no scan-noise or OCR evaluation. This result supports proceeding to a small modular-monolith implementation, but does not justify claiming the milestone complete.

## Tool/license notes checked for the proposed stack

- Jinja's official documentation identifies its BSD-3-Clause license: <https://jinja.palletsprojects.com/en/stable/license/>.
- Faker's project identifies its MIT license: <https://github.com/joke2k/faker/blob/master/LICENSE.txt>.
- Playwright Python's project identifies Apache-2.0 and documents that its matching browser binaries must be installed: <https://github.com/microsoft/playwright-python/blob/main/pyproject.toml>, <https://playwright.dev/python/docs/browsers>.
- Augraphy is MIT-licensed and targets document image augmentation; it is deferred because this spike has no scan noise: <https://github.com/sparkfish/augraphy/blob/dev/LICENSE>.

Versions, transitive licenses, browser installation, and telemetry must be checked again before adding any dependency to the project lock. The first public release target is not a reason to install packages while the package index is unavailable.
