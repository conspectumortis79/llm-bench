# Metrics in detail

This file explains every metric shown in the report and stored in `results/*.json`.
It describes the actual computation, not just the meaning of the labels.

## Basis

Per task and model, the file delivered by the LLM is executed as `candidate.html`.
Exactly this file is also analyzed statically. The report stores per attempt:

- the generated code,
- quality checks from the browser,
- static analysis,
- a11y and performance measurements,
- tokens, costs and times.

The raw data lives in `results/<run-id>.json`. The frontend computes the model and run
aggregates from it.

### Markers in the report

- `~` – costs or tokens are estimated because the API did not deliver usage data.
- `*` – the data basis is incomplete: old runs without static values, missing costs
  or not fully present statics.
- `–` – value not available.

## Task groups

Tasks are organized in groups. Each group defines what is executed and how it is checked:

- **Physics & Animation** – single-file HTML/Canvas animations, executed in a headless
  browser. Functional quality, screenshots, FPS, a11y and performance are measured as
  described in the sections below.
- **Coding** – single-file Python 3 programs (standard library only), executed against
  hidden acceptance tests plus a static Python analysis. There is no browser involved,
  therefore no screenshots, FPS, a11y or performance values, and the Live tab is not
  offered for this group. The demo mode only supports the physics group.

The group of a task is fixed in `tasks.py`; the Python checkers live in `checks/python/`.

### Coding group: what is developed, extended and debugged

The Coding group currently contains five tasks: two Python and three PHP. Both languages use
the same spreadsheet specification so results are comparable across languages. All tasks
require exactly one complete source file per answer; the acceptance tests are **not** part
of the prompt. Python and PHP results are aggregated together into the Coding group
(ranking, token scatter, comparison). The PHP checks run on PHP 8.5 (installed via the
sury repository in the Docker image); the Python checks run on the system Python 3.

#### Task 1 – Spreadsheet engine (build + feature), `py_sheet`

This task runs in two sequential phases. Phase 2 receives the model's own phase-1 code.

**Phase 1 – build.** The model develops a miniature spreadsheet engine from this spec:

- class `Sheet` with `set(cell, value)` and `get(cell)`;
- case-insensitive cell names (`A1`, `b2`), empty cells evaluate to `0`;
- values starting with `=` are formulas: numbers, cell references, `+ - * /` with normal
  precedence, parentheses, unary minus, and `SUM(...)` / `AVG(...)` with comma-separated
  arguments;
- error strings: `#DIV0!` (division by zero), `#CYCLE!` (direct or indirect circular
  references), `#ERROR!` (malformed formula);
- changing a cell must update all dependent cells on the next `get`.

14 hidden tests check this behavior (plain values, references, recalculation chains,
SUM/AVG, precedence, parentheses, division by zero, empty references, direct and indirect
cycles, overwriting formulas, case-insensitivity, unary minus).

**Phase 2 – feature on the own code.** The model extends its previous implementation:

- rectangular range references (`A1:A5`) usable inside `SUM`/`AVG`;
- `IF(cond, a, b)` with comparisons `> < >= <= = <>`, where `=` compares floats with a
  tolerance of `1e-9`;
- ranges participate in dependency tracking and cycle detection;
- all phase-1 behavior must keep working unchanged.

The phase-2 suite contains the 14 phase-1 tests **plus 8 new tests** (range sums, range
recalculation, repeated range reads, IF branches, float equality, cycles through ranges).
Passing phase 2 therefore proves both the new feature and the absence of regressions.

Each phase has its own correction loop: failed tests are reported back to the model
(names and tracebacks, not the test source) until the suite passes or `max_corrections`
is exhausted.

#### Task 2 – Legacy debugging, `py_debug`

The prompt contains a ~200-line legacy spreadsheet engine with a fixed public API and
**six planted defects**. The model must read the complex code, find all defects and fix
them without changing the API:

| Planted defect | Observable consequence |
|---|---|
| Mutable default argument (`cells={}`) | All `Sheet()` instances share one cell dict |
| Late-binding lambdas in the dependent-refresh loop | After `set`, only the last dependent is refreshed, others stay stale |
| Cycle detection only checks direct self-reference | Indirect cycles (A→B→C→A) are not reported as `#CYCLE!` |
| `SUM` consumes/clears the cached range list | A second read of the same range sum returns a wrong value |
| Float comparison with `==` | `IF(0.1+0.2=0.3,1,2)` takes the wrong branch |
| Range dependents are not invalidated on `set` | `SUM(A1:A5)` stays stale after a cell inside the range changes |

Grading uses the full 22-test suite plus **6 probe tests**, one per planted defect.
`debug.fixed / debug.total` (debug precision) records how many of the six defects were
actually fixed; a fix that breaks previously passing tests lowers the functional score.

#### Tasks 3 and 4 – PHP spreadsheet engine, `php_sheet` and `php_debug`

The PHP tasks mirror the Python tasks with the same specification and the same test
semantics (14 phase-1 tests, 8 additional phase-2 tests, 6 bug probes), implemented as
plain PHP scripts without PHPUnit. Each test runs in its own PHP process so that shared
state defects cannot leak between tests.

`php_sheet` builds and extends a single-file PHP 8 `Sheet` class (no frameworks, no
composer). `php_debug` delivers a ~290-line legacy PHP engine with six planted defects:

| Planted defect | Observable consequence |
|---|---|
| `private static array $shared` for cells | All `Sheet` instances share one cell store |
| Closures with `use (&$dep)` built in a loop | After `set`, only the last dependent is refreshed |
| Cycle detection only checks direct self-reference | Indirect cycles are not reported as `#CYCLE!` |
| `SUM` consumes the cached range list via `array_shift` | A refreshed range sum reads an emptied cache |
| Float comparison with `==` | `IF(0.1+0.2=0.3,1,2)` takes the wrong branch |
| Range dependents are not invalidated on `set` | `SUM(A1:A5)` stays stale after a cell inside the range changes |

The PHP static analysis (`checks/php/static_php.php`) uses `php -l` plus the PHP tokenizer:
unused `use` statements, unused local variables, `== null` / `!= null`, empty catch blocks,
static properties sharing state across instances, closures capturing loop variables by
reference, cyclomatic complexity above 10, and security findings (`eval`, shell execution,
`unserialize`). Duplication, SLOC and the score formula match the Python and JS checkers.

#### Task 5 – PHP refactoring, `php_refactor` (PHP 5.6 → 8.5, SOLID)

The prompt contains a chaotic, unreadable PHP 5.6 legacy invoice calculator (globals,
`extract()`, nested ifs, magic numbers, duplicated rounding logic, no types). The model must
refactor it into clean, readable, modern PHP 8.5 code that follows the SOLID principles:
small focused classes (SRP), polymorphism instead of type-switch chains (OCP), substitutable
abstractions (LSP), narrow interfaces (ISP), and constructor injection of abstractions
instead of globals or concrete instantiation inside business classes (DIP). Modern idioms
are expected: `declare(strict_types=1)`, typed signatures, constructor promotion, `match`,
`readonly` where useful.

The behavior must stay exactly identical: 12 hidden tests check the public facade
`calculate_invoice(array $items, string $customerType, ?string $coupon = null): array`
including half-up cent rounding, proportional discount allocation with the remainder on the
last line, per-category tax rates, shipping rules and the 15 % discount cap. The legacy
implementation itself passes these 12 tests, so they measure behavior preservation, not
style.

**SOLID score.** Because SOLID cannot be proven by tests alone, the static PHP analysis
computes a heuristic `scores.solid` (0–100) from structural evidence:

| Principle | Heuristic evidence |
|---|---|
| SRP | more than one class; no god class (> 8 methods per class) |
| OCP | interfaces/abstractions present; no long switch/match chains (> 4 arms) |
| LSP | small interfaces and injectable abstractions (no fat interface > 5 methods) |
| ISP | interface method counts |
| DIP | no `global` / `$GLOBALS`; no concrete `new` inside class bodies (exception throws excluded) |
| Modern PHP | `strict_types`, typed-signature coverage ≥ 80 %, no `extract()` / variable variables |

Each violation deducts from 100 (documented weights in `static_php.php`). For refactoring
tasks the reported code quality is the mean of the general static score and the SOLID score
(50/50), so SOLID enters the quality factor, the ranking and the token scatter exactly like
the other static metrics. The comparison view shows a dedicated `SOLID` column (mean over
tasks that provide a value), and the task drawer lists the score with its findings.

### Runtime guide on the group cards

Each group card in the "New test" drawer shows a rough runtime guide in **whole minutes,
rounded up** (`~N min`, e.g. 140 s becomes 3 min) because some models are slower than the
average. When previous runs exist, the basis is the measured average duration per task of
that group multiplied by the task count and the number of selected models. Without history
it falls back to a documented per-group experience value (physics ≈ 25 s/task, coding ≈
35 s/task, including API time, checks and corrections). The tooltip on the value states
which basis was used and that the value is rounded up. Real durations depend on the model
and are only known after a run.

### How coding attempts are graded

- **Functional quality** = `round(100 * passed / total)` of the hidden test suite of the
  final attempt (for `py_sheet` the final phase). `success` means 100 % passed tests.
- **Static code quality** comes from `checks/python/static_py.py` (standard-library AST
  analysis, no external linter). Errors: syntax errors and security findings (`eval`,
  `exec`, shell execution, unsafe deserialization). Warnings: unused imports, unused
  local variables, mutable default arguments, `== None` / `!= None`, bare `except:`,
  `except Exception: pass`, late-binding lambdas in loops, and functions with cyclomatic
  complexity above 10. Duplication and complexity are measured as in the JS checker.
  The static score uses the same formula as `quality.mjs` (see below).
- **Correction loops** are stored per attempt (`phase`, `kind`, `quality`,
  `static_quality`), plus `corrections`, `first_try` and `static_gain` (static quality of
  the first versus the final attempt).
- The **quality factor** keeps the same 60 % functional / 40 % static weighting as the
  physics group, so coding results appear in the ranking, the token scatter and the
  comparison table (group "Code": code quality, errors/KLOC, warnings/KLOC, security,
  complexity, duplication).

## Functional quality

Functional quality is measured in a headless browser via the Chrome DevTools Protocol.
The weights live in `bench.py` in `CHECK_WEIGHTS`.

| Check | Weight | Meaning |
|---|---:|---|
| `no_errors` | 40 | No JavaScript exceptions and no `console.error` output during the check |
| `has_content` | 20 | The screenshot contains at least 12 distinct colors |
| `animating` | 40 | At least two screenshots differ visibly |

The functional score is the sum of the passed weights:

```text
quality = 40 * no_errors + 20 * has_content + 40 * animating
```

It therefore lies between `0` and `100`.

### Screenshot comparison

The checker takes three screenshots: `A` early, `B` a bit later and `C` later still.
For the pairs `A/B`, `B/C` and `A/C` the share of clearly changed pixels is computed.
`diff_ratio` is the largest of these three values. The animation counts as detectable
when `diff_ratio > 0.002`.

`distinct_colors` is the largest number of distinct colors in any of the screenshots.
The screenshot is sampled on a grid for this; not every pixel is evaluated individually.

### FPS

`fps` is measured via a counter of `requestAnimationFrame` calls:

```text
fps = (frames at end of measurement window - frames at start) / window duration in seconds
```

The measurement window is 2 seconds in a normal run and 1 second in quick mode. The
value measures the number of animation callbacks, not directly the number of actually
painted frames.

### Load time

`load_ms` is the time from navigation start to the `load` event. On timeout a warning
is stored.

## Static code quality

The static analysis runs with `quality.mjs` on the same `candidate.html`.

### SLOC

`sloc` counts non-empty lines without simple comment lines. Block comments are
recognized approximately. It is a practical count for normalization, not a complete
language statistic.

### ESLint

ESLint checks the inline scripts with `eslint-plugin-html`. Used rules include:

- `@eslint/js` recommended rules,
- `eslint-plugin-sonarjs` for code smells and cognitive complexity,
- `eslint-plugin-no-unsanitized` for unsafe DOM sinks,
- rules for `eval`, `new Function`, `max-depth`, `max-params`,
  `max-lines-per-function` and `max-nested-callbacks`.

`no-undef` is deliberately disabled because p5.js and other CDN libraries provide global
names that are not statically known. Runtime errors are detected in the browser check
instead.

`sonarjs/no-unenclosed-multiline-block` distinguishes compact writing style (statements
following an unbraced control statement on the same line) from misleadingly indented
multiline blocks. Compact-style findings are counted as warnings, misleading multiline
blocks remain errors.

### HTML-Validate

`html-validate` checks HTML structure, required attributes and WCAG rules. Missing
`lang` attributes, missing `<title>` elements and similar points are recorded as
warnings so that the minimized reference solutions do not fail solely because of them.

### Stylelint

Stylelint checks `<style>` blocks with `postcss-html`. It uses the
`stylelint-config-recommended` base plus rules for invalid colors, duplicate
properties, unknown units and similar correctness problems. Style rules that only
concern formatting are deliberately not counted as quality errors.

### Security

Security findings are formed from ESLint messages of these rules:

- `no-unsanitized/property`
- `no-unsanitized/method`
- `no-eval`
- `no-implied-eval`
- `no-new-func`

`security_high` counts messages with severity `error`, `security_medium` the rest.
In the model comparison only `security_high` is shown as its own metric; medium values
live in the detail drawer (metrics tab).

### Complexity

The complexity metrics are read from ESLint messages:

- `complexity` → maximum cyclomatic complexity,
- `sonarjs/cognitive-complexity` → maximum cognitive complexity,
- `max-lines-per-function` → longest reported function,
- `max-params` → highest reported parameter count,
- `max-depth` → deepest reported nesting.

`max-nested-callbacks` is also checked, but only flows into the number of complexity
warnings; no maximum value is stored for it.

Important: `max_cognitive = 0` means "no message above the threshold", not "measured
complexity exactly 0". The actual complexity below the threshold is not stored.

`complexity` (comparison metric) is the number of all messages of these rules.

### Duplication

`jscpd` analyzes the single solution and delivers the duplication share:

```text
duplication_percent = duplicated_lines / lines * 100
```

No duplicates are counted across different models or runs.

### Formatting

Prettier checks with the HTML parser whether the file is formatted. The result
(`format.ok`) is informational only and does not enter the static score.

### Static score

Security findings are counted additionally to their error or warning weight.
The raw values are weighted:

```text
weighted = errors * 4
         + warnings * 0.5
         + security_high * 8
         + security_medium * 4
```

Normalization uses a minimum basis of 60 lines:

```text
basis_lines = max(sloc, 60)
density = weighted / basis_lines * 1000
static_score = round(100 * max(0, 1 - density / 120))
```

Thus:

- `100%` = no weighted violations,
- `0%` = at least 120 weighted violations per 1000 lines,
- small files are not disproportionately punished solely for their brevity.

Errors and warnings come from ESLint, HTML-Validate and Stylelint combined.
`errors_per_kloc` and `warnings_per_kloc` on the other hand are computed with the actual
`sloc` and serve as raw information.

## Accessibility

`axe-core` runs in the rendered DOM after the screenshot and FPS measurements. Used tags:

- `wcag2a`
- `wcag2aa`
- `wcag21a`
- `wcag21aa`
- `wcag22aa`
- `best-practice`

Violations are counted by impact:

- `critical`
- `serious`
- `moderate`
- `minor`

The comparison metric `a11y` is the sum of `critical + serious` per task.
The detail drawer additionally shows the concrete rules and the number of affected nodes.

Important: for canvas animations `axe-core` only checks the DOM, not the drawn canvas
content. The a11y values are therefore a statement about the HTML shell and the rendered
DOM elements, not about the visual animation.

## Performance

The performance values come from the Chrome DevTools Protocol. They are
machine-dependent and should only be compared within the same run.

| Field | Meaning |
|---|---|
| `long_tasks` | number of long tasks over 50 ms |
| `long_task_ms` | sum of long task durations |
| `frame_ms.p50` | median of `requestAnimationFrame` intervals |
| `frame_ms.p95` | 95th percentile of frame intervals |
| `frame_ms.p99` | 99th percentile of frame intervals |
| `heap_mb` | used JS heap at the end of the measurement |
| `nodes` | number of DOM nodes at the end |
| `layouts` | layout counter during the measurement window |
| `style_recalcs` | style recalculations during the measurement window |
| `script_ms` | script runtime in the measurement window |
| `task_ms` | total task runtime in the measurement window |

`layouts`, `style_recalcs`, `script_ms` and `task_ms` are differences between the
measurement start after loading and the end of the measurement. `heap_mb` and `nodes`
are snapshots at the end.

## Costs

### Cost per task

The real billing from the API response (`usage.cost`) is preferred. If absent, the
OpenRouter endpoint `/generation` is used. If that is also missing, an estimate from
model prices is made. In that case the value is marked with `~`.

Task costs include all correction attempts.

### Raw price per 1M tokens

```text
raw_cost_per_mtok = total_cost / total_tokens * 1_000_000
```

`total_tokens` is the sum of prompt and output tokens. The model aggregation only uses
tasks for which both costs and tokens are present. `costComplete` indicates whether
costs are present for all tasks.

### Quality factor per task

```text
functional = quality / 100
static_quality = static_quality / 100

quality_factor = 0.6 * functional + 0.4 * static_quality
quality_factor = max(0.1, min(1, quality_factor))
```

If no static quality is present, only functional quality is used. This is marked with
`*` in the report.

The factor lies between 10% and 100%. 100% means: no quality penalty.

### Quality factor per model

The model value is the **unweighted mean** of the task factors:

```text
quality_factor_model = mean(quality_factor_i)
```

With complete data this equals exactly
`0.6 * mean(functional_i) + 0.4 * mean(static_quality_i)` and is therefore consistent
with the means shown in the comparison. An earlier token weighting was removed because
it made ranking and display contradictory: tasks with many tokens skewed the factor
relative to the unweighted metric means.

### Effective price per 1M tokens

```text
effective_cost_per_mtok = raw_cost_per_mtok / quality_factor_model
```

Poorer measured quality increases the effective token price. The maximum surcharge is
limited to 10x by the 10% lower bound.

### Surcharge

```text
rework_factor = 1 / quality_factor
```

Examples:

- `1.00x` = no quality penalty
- `1.25x` = 25% effective surcharge
- `2.00x` = double effective price

### Cost per success

```text
cost_per_success = total_cost / number_of_functionally_successful_tasks
```

"Successful" here means `quality == 100`, i.e. all functional browser checks passed.
With zero successes no value is shown.

### Effective cost per task

```text
effective_cost_per_task = task_cost / quality_factor_task
```

This value lives in the detail drawer (metrics tab). It is not a real invoice but a
model calculation for the price of a qualitatively full-value task.

## Tokens and time

| Field | Meaning |
|---|---|
| `tokens.prompt` | prompt tokens across all attempts |
| `tokens.completion` | output tokens across all attempts |
| `tokens.total` | prompt + completion |
| `tokens.estimated` | `true` if the API did not deliver usage |
| `api_time_s` | sum of API response times |
| `check_s` | browser check time of one attempt |
| `static_s` | static check time of one attempt |
| `duration_s` | API time + browser check time + static time |
| `tokens_per_s` | output tokens / API time |

## Corrections and success

| Field | Meaning |
|---|---|
| `corrections` | number of correction attempts |
| `success` | `true` if the final functional quality is 100% |
| `first_try` | `true` if the task passed without correction |
| `static_gain` | `final_static_quality - initial_static_quality` |
| `initial_static_quality` | static score of the first attempt |
| `final_static_quality` | static score of the last attempt |

The correction loop returns only functional error messages to the model. Static
findings are not fed back to the model, so the benchmark measures actual code quality
without additional lint hints.

## Aggregation in the report

### Per task

- `quality`: final functional score
- `static_quality`: final static score
- `a11y`: counters and findings
- `performance`: runtime values
- `attempts`: all attempts with their own values
- `static`: summary of the static analysis
- `static_time_s`, `api_time_s`, `duration_s`

### Per run

- sums of tokens, costs, time and corrections
- means of functional and static quality
- `effectiveCostPerMtok`, `reworkFactor`, `costPerSuccess`
- success count

### Per model

- means across all runs and tasks
- `codeQuality`, `errorsKloc`, `warningsKloc`
- `securityHigh`, `complexity`, `duplication`, `a11y`, `fps`, `longTasks`
- `success`, `firstTry`, `corrections`
- `tokens` (avg per task), `tokensTotal` (sum across all tasks and runs),
  `time`, `timeTotal` (sum of duration_s across all tasks and runs), `speed`
- `raw`, `eff`, `rework`, `cost`, `costTotal`, `costSuccess`, `factor`

### Overview and token scatter

The overview shows three callouts (best quality factor, best effective price, fastest
output), a ranking by quality factor and a scatter plot:

```text
x = quality_factor_model in %
y = tokensTotal = sum of all prompt and output tokens across all tasks and runs
point label = name · costTotal ($) · timeTotal (s)
costTotal = sum of all task costs in $ across all runs
timeTotal = sum of duration_s across all tasks and runs, in seconds
```

All points are equal size; name, total cost and total duration stand as one label at the
point (right, or left when near the edge), placed without overlap. The target zone bottom right marks high quality (factor ≥ 90%) with low
token usage (≤ half of the axis maximum). Bottom right = efficient: good quality with
few tokens. The hover tooltip names factor, tokens sum and total cost.

## Limits of interpretation

- Static analysis measures violations and structure, not aesthetics or creative quality.
- `max_cognitive = 0` means "below the threshold", not "exactly zero".
- A11y cannot evaluate canvas content.
- Performance is machine- and load-dependent.
- The quality factor and effective costs are a documented model calculation,
  not measured labor or rework cost.
- Prompt fidelity is not automatically evaluated; the task prompts are deliberately open.
- The 1–5 star rating in the report is a subjective human addition and does not enter
  the automatic cost or quality formulas.

## Reproducibility

The versions of ESLint, HTML-Validate, Stylelint, jscpd, Prettier and axe-core are
stored in the static report under `tool_versions`. The static rules live in
`eslint.config.mjs` and in `quality.mjs`; the functional weights live in `bench.py`;
the cost and aggregation formulas live in `web/app.js`.

If a tool of the static analysis fails (`tool_errors`), the static score for that
attempt is not computed (`null`) and marked with `*` in the report, instead of showing
a distorted value.
