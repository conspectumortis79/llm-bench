# LLM Code-Benchmark

Tests LLMs with creative animation prompts (springs, rain on an umbrella, fractal tree,
starling murmuration, melting glacier, ant colony) and shows the results as a clear HTML report with
a direct comparison between the tested models.

## What the report looks like

Two tested models (here `demo-fast-coder` and `demo-slow-thinker`) side by side.
The interface is organized into five tabs: Overview, Compare, Tasks, Live, History.

**Overview** – callouts (best quality, best effective price, fastest output),
a ranking by quality factor and a scatter plot of token usage vs. quality factor:
equal point sizes, total cost in $ and total duration in s as a label at each point,
target zone bottom right (high quality with few tokens):

![Overview with ranking and token scatter](docs/screenshot-uebersicht.png?v=2)

**Metric comparison** – grouped, collapsible table (Function, Code quality,
Browser & a11y, Economics) with all metrics, best value marked green,
ⓘ icons explain every metric on hover:

![Direct comparison of two models](docs/screenshot-vergleich.png?v=2)

**Task matrix** – screenshot, functional quality, code quality, tokens, time
and effective price per task and model; clicking a cell opens the detail drawer
with frames, metrics, attempt history and code:

![Task matrix with screenshots per model](docs/screenshot-matrix.png?v=2)

**Live comparison** – both animations run sandboxed side by side in the browser,
task selectable via dropdown:

![Live comparison of two animations](docs/screenshot-live.png?v=2)

**Detail drawer** – result (frames + check pills), metrics with ⓘ explanations,
attempts as a timeline with error messages and code, star rating and live preview:

![Detail drawer with metrics](docs/screenshot-drawer.png?v=2)

## What is measured

A complete explanation of all formulas, raw values and limits lives in
[details.md](details.md).

- **Functional quality**: automatic check in a real headless browser (Chromium via CDP)
  - 40% error-free (no JS errors/exceptions)
  - 20% visible content (screenshot is not empty/single-colored)
  - 40% animation (two screenshots seconds apart differ visibly)
  - additionally: FPS, screenshots, live preview and the generated code in the report
- **Static code quality**: separate check on the actually executed `candidate.html`
  - ESLint with `@eslint/js`, `eslint-plugin-html`, `eslint-plugin-sonarjs` and
    `eslint-plugin-no-unsanitized`: JS errors, unused variables, complexity,
    nested blocks, unsafe DOM sinks, `eval`/`new Function`
  - HTML-Validate: HTML5 structure, required attributes, WCAG rules
  - Stylelint with `postcss-html`: CSS errors, invalid values, duplicates
  - jscpd: duplicates within the solution
  - Prettier: formatting, informational only
  - Score: errors weighted 4x, warnings 0.5x, security high an additional 8x/medium an
    additional 4x, normalized to 1000 lines of code (minimum basis 60 lines);
    100% = no weighted violations. The raw values (errors, warnings, security,
    complexity, duplication) are also shown in the report.
- **Accessibility**: `axe-core` in the rendered DOM, separated into critical/serious/
  moderate/minor. Canvas content itself cannot be checked.
- **Performance**: long tasks, p50/p95/p99 frame time, JS heap, DOM nodes, layouts and
  script duration from the Chrome DevTools Protocol. Machine-dependent, therefore only
  comparable within the same run.
- **Tokens**: prompt/output tokens per task and in total (from API usage, otherwise
  estimated and marked with `~`)
- **Speed**: API time, browser check, static analysis, total time, output tokens/s
- **Corrections**: if the browser check fails, the model receives the error message and
  must fix it (max. `--max-corrections`, default 3). Every attempt is counted and logged
  with tokens/time/result.
- **True parallelism**: each of up to 4 models runs in its own worker thread with its own
  persistent HTTP keep-alive connection to the API (one TLS handshake per model instead
  of per request). Connections are never shared between threads, there are no common
  locks on the request path – requests do not hinder each other.
  Proof: `python3 tests/parallel_check.py` (mock OpenRouter server measures concurrency,
  connection count, wall time and latency inflation; phase B runs the complete pipeline
  with 4 parallel browser checks).
- **Cost per task and model** (OpenRouter): prefers the real billing from the API response
  (`usage.cost`), otherwise the `/generation` endpoint (`total_cost`), otherwise an
  estimate from OpenRouter model prices (prompt/completion per Mtok, marked with `~`).
  Corrections count into the task cost. Displayed in: detail drawer, attempt history,
  matrix, compare (avg per task + sum per model), run row and live comparison.
- **Quality-adjusted cost**: raw price per 1M tokens is offset against the measured
  output quality:
  - Quality factor = 60% functional quality + 40% static code quality,
    minimum 10%, maximum 100%
  - Model value = unweighted mean of the task factors (consistent with the displayed
    metric means)
  - Raw price / 1M tokens = cost / prompt and output tokens
  - Effective price / 1M tokens = raw price / quality factor
  - Surcharge = 1 / quality factor
  - Cost per success = total cost / number of functionally successful tasks
  - A11y and performance do not enter the cost factor. Security is already included in
    the static score. This is a model calculation, not measured labor cost. For old runs
    without static values only functional quality is used, marked with `*`.

## Requirements

- Python 3 (standard library, no packages needed)
- Node.js ≥ 22.22.2 (ESLint 10 and Stylelint 18 require this version)
- npm dependencies: `npm install` (ESLint, HTML-Validate, Stylelint, axe-core, jscpd, Prettier)
- Chromium/Chrome: found automatically (Playwright cache `~/Library/Caches/ms-playwright`,
  `/Applications/Google Chrome.app`, …). Alternatively set `CHROME_PATH=/path/to/binary`.
- CA certificates for HTTPS: the Docker image installs `ca-certificates`. If the trust
  store is still missing (e.g. minimal Python installations), the code automatically
  loads an existing system bundle (`/etc/ssl/cert.pem`, `/etc/ssl/certs/ca-certificates.crt`,
  `/etc/pki/tls/certs/ca-bundle.crt`).

## Docker (recommended)

```bash
docker compose up -d --build
```

Then open **http://127.0.0.1:8790** – everything else happens in the browser.

### Start with automatic browser opening (Windows, macOS, Linux)

```bash
python3 start.py              # like docker compose up (foreground) + browser once ready
./start.sh                    # same via wrapper on macOS/Linux
start.cmd                     # same via wrapper on Windows
python3 start.py --detached   # up -d, open browser, launcher exits
python3 start.py --no-open    # without browser automation
```

The launcher runs `docker-compose up` (or `docker compose up`), waits until
http://127.0.0.1:8790/ responds (including image build, up to 600 s) and then opens the
page in the **system default browser** – via Python's `webbrowser` module on Windows,
macOS and Linux. `--port` and `--timeout` adjust the wait target and patience.

Note: a plain `docker compose up` cannot open the host browser: the container is
isolated from the host's desktop session and Compose has no host hooks. The browser
automation therefore lives in the host-side launcher.

At startup the container prints visibly under which address it runs
(`docker compose logs` or `docker logs`):

```
Server gestartet:
  Bind:            0.0.0.0:8790
  IP (Container/Netz): http://172.18.0.2:8790
  Lokal (Host-Mapping): http://127.0.0.1:8790
  Hostname:        <container-id>
```

The same address is shown in the footer line of the web interface (server info).

1. In the "New test" drawer (right) paste the OpenRouter API key (from openrouter.ai/keys)
   into the field and press "Save key". The key is stored server-side in the volume
   (chmod 600), shown masked and can be changed or removed there at any time.
2. Select up to 4 models in the searchable dropdown → "Start test".
   The runs execute in parallel inside the container (including headless Chromium for
   the browser checks), progress is shown live, afterwards the results stand side by side.
3. Running tests can be stopped at any time via **"Cancel test"** in the progress panel:
   open API connections and browser check processes are terminated immediately,
   already finished tasks remain as a partial run with an "Aborted" badge.
4. After successful completion the test drawer closes automatically and the
   **overview** shows the new results; a toast confirms completion.

Results, screenshots, configuration and model cache live in the volume `llmbench-data`
and survive container restarts and updates (`docker compose up -d --build`).

**Security note:** the container server listens on 0.0.0.0, the port mapping in
`docker-compose.yml` exposes it to the host. Whoever reaches the port can set the key
and start tests at your expense. Run locally only or behind an authenticated reverse
proxy; change the mapping to `127.0.0.1:8790:8790` if needed.

## Usage (without Docker)

```bash
npm install                                         install Node dependencies
python3 bench.py config --api-key sk-or-v1-…       store OpenRouter key (config.json, chmod 600)
python3 bench.py config                            show configuration (key masked)
python3 bench.py models                            load + cache OpenRouter model list
python3 bench.py serve                             report + test control in browser (port 8790)
python3 bench.py selftest
python3 bench.py demo
python3 bench.py run --model gpt-4o-mini
python3 bench.py run --models openai/gpt-4o,anthropic/claude-sonnet-4,google/gemini-2.5-pro,meta-llama/llama-4-maverick
python3 bench.py run --model llama3.1 --base-url http://localhost:11434/v1 --api-key dummy
python3 bench.py run --model my-model --tasks fractal_tree,murmuration --max-corrections 5
python3 bench.py report
node quality.mjs /path/to/candidate.html                 run the static check manually
```

In serve mode the key can also be set/changed/removed directly in the web UI without CLI.

**Recommended path (dropdown + parallel tests):**
1. `python3 bench.py config --api-key sk-or-v1-…` (key from openrouter.ai/keys)
2. `python3 bench.py serve`
3. Open http://127.0.0.1:8790 → in the "New test" drawer (right) select up to 4 models in
   the searchable dropdown → "Start test". The runs execute in parallel, progress is
   shown live per model, afterwards the results appear automatically side by side
   (comparison table, screenshot matrix and live comparison of the animations).

Without an API key the drawer offers a "Start demo test" button (simulated models,
real browser and static checks). Double-clicking `web/index.html` remains pure view mode.

- `run`: real LLM via an OpenAI-compatible chat completions API.
  Key/base URL: `--api-key`/`--base-url` > `config.json` (OpenRouter) > `OPENAI_API_KEY`/`OPENAI_BASE_URL`.
  `--models` accepts up to 4 comma-separated IDs and tests them in parallel.
- `demo`: two simulated models with real browser checks and a real correction loop,
  but without an API key. Demo runs are marked with a "Demo" badge and always included.
- `selftest`: verifies browser and static checker against five reference animations.
- `report`: rebuilds `data.js` in the project root from all `results/*.json`.
- `serve`: local server (127.0.0.1 only) with report and API (`/api/config`, `/api/models`,
  `/api/run`, `/api/jobs`). On port collision: `--port 8791`.

## Languages

The report supports **German, English and Spanish**. The language can be switched in the
top right menu and is stored in the browser. On first visit the browser language is used
if supported; otherwise the report starts in German. All static texts, info boxes, status
messages and dynamic labels are translated. Technical linter messages and generated code
remain unchanged.

## Report features

- Five tabs: Overview, Compare, Tasks, Live, History; model chips in the toolbar select
  any number of tested LLMs for all views, selection is persisted
- Overview: callouts, ranking by quality factor and token scatter
  (tokens sum vs. factor, total cost and total duration as label at the point,
  equal point sizes, target zone)
- Test drawer ("New test", right) with searchable model dropdown (OpenRouter catalog,
  max. 4 at once); the selected models stay visible as removable chips regardless of
  search filter or scroll position, options (quick check, max corrections, temperature –
  each with an ⓘ explanation), live progress per model (pulsing dot, animated bar) and
  automatic reloading of results; after successful completion the drawer closes and the
  overview shows the new results
- Compare: grouped, collapsible table with all metrics, including the tool metrics
  (lint errors/warnings per 1000 lines, security high, complexity hints, duplication);
  best value marked green
- Task matrix with screenshots per model and task; click opens the detail drawer
- Detail drawer with tabs: Result (two frames + check pills + errors/warnings),
  Metrics (grouped, incl. a11y and performance values, static/a11y findings),
  Attempts (timeline with error messages and code per attempt), Code (final solution);
  plus star rating and a jump into the live preview
- Live comparison: up to 4 animations side by side in sandboxed iframes, task selectable
  via dropdown. The iframes are only rendered while the Live tab is active: this saves
  CPU (no hidden animations) and avoids Firefox DevTools security messages
  ("may not load or link to file:///") that Firefox emits when attaching to a page
  that already contains sandboxed null-principal frames
- History: compact run table (time, model, avg quality, avg code, raw cost, effective
  $/Mtok, status); expanding a row shows the run's tasks and opens the drawer
- Own 1–5 star rating per task in the drawer (stored locally in the browser);
  subjective addition, does not enter formulas or the comparison
- ⓘ info icons on all metrics (compare table, ranking, drawer, history columns,
  matrix meta) and on the test options: hover or keyboard focus shows an explanation;
  the boxes are aligned to the viewport and never clipped
- Cancel button in the job panel stops running tests immediately (incl. browser
  processes); partial results are stored with an "Aborted" badge; on cancel the drawer
  stays open
- Server address (IP/port/bind/hostname) at startup in the log and in the footer line
  of the interface
- "Delete tests" in the main page toolbar (right-aligned with the "New test" button)
  and in the test drawer, with confirmation right next to it: removes all runs,
  screenshots and ratings and restores the first-start state – the API key is kept.
  While a test is running the reset is rejected (cancel first).
- Without an API key the test drawer shows a notice callout with a link to
  openrouter.ai/keys explaining that real tests need a key
- Language top right (DE/EN/ES), persisted; on first visit browser language, else German

## First checkout (without data)

`data.js`, `results/`, `web/shots/`, `config.json` and `models_cache.json` are excluded
via `.gitignore` and do not land in the repository. The application also starts without
these files: it shows the empty state ("No results yet").
`serve` or the Docker container generate `data.js` at startup automatically from the
(existing or new) runs; in `file://` mode the notice with the start commands appears
until the first `python3 bench.py report`/`demo`/`run`.

## Files

```
bench.py        runner, API connection, correction loop, parallel tests, server, costs, result management
checker.mjs     headless browser check via CDP (errors, content, animation, FPS, a11y, performance, screenshots)
quality.mjs     static check (ESLint, HTML-Validate, Stylelint, security, jscpd, Prettier)
eslint.config.mjs  ESLint rules for generated HTML/JS solutions
package.json    Node dependencies and start scripts
package-lock.json  pinned Node dependencies
tasks.py        the five test prompts + reference/demo animations
config.json     OpenRouter configuration (api_key, base_url), local with chmod 600
models_cache.json  cached OpenRouter model list (24 h)
results/        one JSON per run (raw data)
web/            report (index.html, style.css, app.js, i18n.js, data.js, shots/)
tests/parallel_check.py  proof of independent parallelism (4 concurrent API requests)
start.py        cross-platform launcher: docker compose up + default browser once ready
start.sh / start.cmd  wrappers for macOS/Linux and Windows
mockup.html     standalone design mockup of the interface (sample data, DE/EN/ES)
docs/           screenshots for this README
Dockerfile      node:22.22.2 + python3 + chromium, server on 0.0.0.0:8790
docker-compose.yml  port mapping + volume llmbench-data for persistence
LICENSE         MIT license
details.md      detailed explanation of all metrics and formulas
```

Delete everything and start over: `rm -rf results web/shots data.js && python3 bench.py report`

## License

This project is licensed under the MIT license. Copyright (c) 2026 Panagiotis Michailidis.
The full license text is in [LICENSE](LICENSE).
