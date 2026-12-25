# Izina

Search Kinyarwanda names, check a spelling or reuse the dictionary in an app.

1. In PowerShell, open the project folder and start the local app. It uses Node.js 20+ and Python 3.8+ with no packages to install.

   ```powershell
   Set-Location 'C:\Users\Fabrice\My_Documents\Programming\Microservices\izina'
   npm run dev
   ```

2. Open [Izina](http://127.0.0.1:3049/). Type `Uwi` for completions or `Mugihsa` for a suggestion. Select a name to see counts or copy it.
3. Choose **Import** to add names or **Download** for SQLite, JSON, CSV, plain text or a [10-name Gboard trial](#try-gboard-on-android).

The server listens on this computer only. The browser loads the dictionary once and searches locally. Bookmarks stay in this browser. Use **Ctrl+C** to stop the server.

## Manage the VPS dictionary

[izina.myweb.rw](https://izina.myweb.rw/) serves the public dictionary, downloads and lookup API. To import into the live database from Windows, open a PowerShell window and run the following command.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:13049:127.0.0.1:13049 fabvps
```

Open [VPS imports](http://127.0.0.1:13049/) and choose **Import**. Keep the SSH window open until the import finishes, then press **Ctrl+C**. Changes to the local preview on port 3049 stay on your PC. The VPS stores its own copy in the `izina_dictionary` Docker volume, including import history. Back up the volume before a migration. The volume is initialized once from the repository's seed list.

On the VPS, check the deployment with the following commands.

```sh
cd ~/Projects/apps/show/izina
sudo docker compose ps
sudo docker compose logs --tail=60 backend_izina frontend_izina
```

Caddy routes to `frontend_izina:80` on `caddy_network`. Nginx serves the static files and forwards public data and lookup requests to `backend_izina:3049`. The private editor binds only to the VPS loopback address. The site block is in [deploy/izina.myweb.rw.caddy](deploy/izina.myweb.rw.caddy). Keep the mounted copy under `~/Projects/infra/caddy/sites/` in sync if routing changes.

## Import names from CSV or Excel

1. Open **Import** and choose a CSV or XLSX containing only new observations. The two example files below produce the same preview. Use **Cancel** if you are just testing.
2. Check the worksheet, name column, header and frequency setting. The preview shows the current observed count, how much will be added and the resulting count. Correct any flagged rows in your file and choose it again.
3. Select **Confirm import**. Izina updates search, the local API and every export immediately. Use **Import → History** to check the saved file, date and totals.

| File layout | Frequency setting | Example |
| --- | --- | --- |
| One name per row, including repeats | Count each row once | [Repeated names](frontend/assets/repeated.csv) |
| A name and a positive whole number | Use Frequency, Count or Times seen | [Names with counts](frontend/assets/frequencies.csv) |
| A workbook with first and last names | Select the relevant column, usually Lastname | The default sheet is All names when present |

**Counts are additive.** Two rows for Mugisha or a frequency of 2 both add 2 to the existing observed and reported counts. Repeated entries in a frequency column are summed. Capitalization differences merge, while accents and different spellings stay distinct. If the selected cell contains several words, each receives the row's count.

Choose one worksheet per file. If other sheets contain independent batches, export them separately. Izina blocks the original workbook and exact copies of imported files even when renamed. A different file with identical totals to a previous import requires an extra confirmation. It cannot detect partial overlaps, so avoid cumulative reports containing records you have already imported.

Use plain values in XLSX or UTF-8 CSV, with up to 10 MB and 50,000 data rows. For older Excel files use **Save As → XLSX**. Keep only the columns you need. Files are processed on this computer. The local history stores filenames, worksheet names, date, totals, file fingerprints and grouped name counts. It does not retain the uploaded file.

## Reuse the dictionary

| File | Contents |
| --- | --- |
| [data/izina.csv](data/izina.csv) | Current spellings and counts including confirmed imports |
| [data/names.csv](data/names.csv) | The original spellings and starting counts |
| [data/izina.sqlite](data/izina.sqlite) | A portable SQLite database with an indexed search key |
| [data/izina.json](data/izina.json) | An array of entries with `name`, `observed` and `reported` |
| [data/izina.txt](data/izina.txt) | One spelling per line in UTF-8 |
| [data/review.csv](data/review.csv) | A short list of spellings for human review |

`npm run build` recreates the exports from the original CSV, local additions and confirmed imports. Both `npm run dev` and `npm test` run this first. Keep a separate copy if you want to edit a generated database.

**Back up** `data/names.csv`, `data/source.sha256`, and, if present, `data/imports.json` and `data/additions.txt` together. The latter two stay outside Git. Replacing the original CSV with a merged export would count imports twice.

### JavaScript

Copy [dictionary.js](dictionary.js) and the JSON file for offline use. The module works in browsers and Node. For Node, save the following as an `.mjs` file at the project root.

```js
import { readFileSync } from 'node:fs'
import { createDictionary } from './dictionary.js'

const entries = JSON.parse(readFileSync(new URL('./data/izina.json', import.meta.url)))
const izina = createDictionary(entries)
console.log(izina.lookup('Uwimana'))
console.log(izina.search('Uwi', { limit: 3 }).results)
console.log(izina.search('Mugihsa').results)
```

### HTTP

| Local GET request | Result |
| --- | --- |
| [Exact lookup](http://127.0.0.1:3049/api/v1/lookup?q=Uwimana) | `known` and the matching `entry`, or `false` and `null` |
| [Completions](http://127.0.0.1:3049/api/v1/suggest?q=Uwi&limit=3) | `exact`, `kind`, `total` and up to three `results` |
| [Spelling suggestions](http://127.0.0.1:3049/api/v1/suggest?q=Mugihsa) | The same response with `kind` set to `similar` |

Use `/api/v1/lookup?q=...` or `/api/v1/suggest?q=...`. Send one name or prefix in `q` (1–64 characters). Suggestions default to five results. The optional `limit` accepts 1–20. Invalid parameters return HTTP 400.

Lookup ignores capitalization and surrounding spaces while preserving accents. Suggestions also match unaccented input. A full match comes first, followed by prefix matches ranked by observed count and then alphabetically. If there is no prefix match, Izina looks for a missing, added, swapped or mistyped letter. It allows one edit for 4–7 letters or two for longer names, with fewer edits first. No matches give `kind: "none"`. The caller decides what to accept.

### SQLite

Open `data/izina.sqlite` with any SQLite client. The `names` table stores the display spelling and a separate lowercase search key without combining marks.

```sql
SELECT name, observed, reported
FROM names
WHERE search_key GLOB 'uwi*'
ORDER BY observed DESC, name
LIMIT 3;
```

## Maintain the list

**Add a spelling** by creating `data/additions.txt` with one alphabetic name per line. Restart `npm run dev`. These local additions survive a workbook refresh, have zero source counts, and appear in the database, JSON and plain text. An existing spelling takes precedence over a capitalization duplicate. Additions stay out of Git.

**Replace the original source** only during initial setup. The following command replaces the base CSV and is disabled once any import has been confirmed. For incremental updates use **Import** in the app. Keep the workbook outside this repository.

```powershell
python tools/dictionary.py --import-xlsx "C:\Users\Fabrice\My_Downloads\names_pdf\Rwandan_names.xlsx"
npm test
```

Restart the server after making changes. The importer reads cell values without running formulas. It expects the sheet names and headers from the original workbook. Review changes to `data/names.csv` before publishing any data.

### What the counts mean

The initial import preserves all 4,249 spellings in **Unique Kinyarwanda names**. For each spelling, `reported` is the sheet's **Times seen** value. The importer calculates `observed` by splitting both columns in **All names** on whitespace and counting exact matches after Unicode normalization. It exports only listed spellings and counts. No full name pairs are copied.

The 15,075 rows yielded 15,382 matching words. The summary reports 17,179 occurrences. Counts differ for 448 names. The source does not explain the gap. These numbers describe this workbook only. Lookup answers whether a spelling is listed. It cannot determine a person's nationality or establish that another spelling is wrong.

The initial review list contains 24 entries under four letters or ending in a consonant. These are review cues only. For instance, check **All names** cell B696 for a possible word split. The importer keeps each spelling unchanged. Review possible errors and confirm permission to redistribute the dataset before a public release.

## Try Gboard on Android

The [sample ZIP](data/izina-gboard-sample.zip) contains the ten most frequently observed spellings without shortcuts, for all languages. It follows a [community description of the Gboard format](https://gist.github.com/opain-replika/6a0d788bc9f98183a2020f1fd84fcdd7). Device import is experimental.

1. With [Kinyarwanda enabled in Gboard](https://support.google.com/gboard/answer/6380730?co=GENIE.Platform%3DAndroid&hl=en), try typing and dictating **Iradukunda**, **Ishimwe** and **Uwimana** in a draft. Keep the results for comparison.
2. Copy the ZIP to the phone. In Gboard settings, open **Dictionary → Personal dictionary → All languages → ⋮**. If available, [export a backup first, then import](https://www.tomsguide.com/phones/android-phones/this-hidden-android-feature-can-turbocharge-autocorrect-and-stop-all-your-ducking-mistakes) the sample ZIP.
3. Repeat the same test. Compare keyboard suggestions and microphone output separately. Google [supports Kinyarwanda voice typing](https://blog.google/intl/en-africa/products/connect-communicate/voice-typing-for-african-languages/), but the effect of adding spellings on dictation is unknown. Izina does not change the phone or train a speech model.

<details>
<summary>Artwork</summary>

[The hills illustration](frontend/assets/hills.png) was made with the built-in image generation tool using this prompt.

> Wide panoramic landscape illustration for the right half of the home page of Izina, a Kinyarwanda dictionary. A beautiful intricate vintage engraved ink drawing of Rwanda's thousand hills, contour lines of terraced tea fields winding across undulating hills, a little cluster of Rwandan houses and narrow tall eucalyptus on a ridge near the right, receding misty layers of ridges, distant Virunga volcanic peaks, 3 tiny soaring birds, a large single flat muted tangerine sun high behind the mountains. Two-color woodblock print, rich very dark forest green ink with bottle green and soft muted sage atmospheric hatching and one bold orange disc, on a clean pure white paper background. Authentically hand cut fine tapered pen strokes, high end contemporary literary book illustration, crisp detail with beautiful strong, varied darks in foreground, serene poetic mood. Super wide horizontal composition approximately 2.3:1. The illustration is an isolated vignette on white with organic tapering edges fading to completely pure white on the left and along the lower rim, with a little white margin on all sides, no hard rectangle, no frame, no drop shadow. Fill the width. No text, no letters, no page mockup, no watermark.

</details>
