import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ESLint } from 'eslint';
import { HtmlValidate } from 'html-validate';
import stylelint from 'stylelint';
import * as prettier from 'prettier';

const require = createRequire(import.meta.url);
const ROOT = path.dirname(fileURLToPath(import.meta.url));
const ESLINT_CONFIG = path.join(ROOT, 'eslint.config.mjs');
const VIRTUAL_FILE = path.join(ROOT, '.quality-candidate.html');
const JSCPD_CLI = require.resolve('jscpd/run-jscpd.js');

const HTML_CONFIG = {
  extends: ['html-validate:recommended', 'html-validate:a11y'],
  rules: {
    'doctype-style': 'warn',
    'element-required-attributes': 'warn',
    'element-required-content': 'warn'
  }
};

const STYLELINT_CONFIG = {
  extends: ['stylelint-config-recommended'],
  rules: {
    'color-no-invalid-hex': true,
    'declaration-block-no-duplicate-properties': true,
    'declaration-block-no-shorthand-property-overrides': true,
    'font-family-no-duplicate-names': true,
    'keyframe-declaration-no-important': true,
    'media-feature-name-no-unknown': true,
    'no-duplicate-selectors': true,
    'no-invalid-double-slash-comments': true,
    'property-no-unknown': true,
    'selector-pseudo-class-no-unknown': true,
    'selector-pseudo-element-no-unknown': true,
    'unit-no-unknown': true
  }
};

const SECURITY_RULES = new Set([
  'no-eval',
  'no-implied-eval',
  'no-new-func'
]);

const COMPLEXITY_RULES = new Set([
  'complexity',
  'max-depth',
  'max-lines-per-function',
  'max-nested-callbacks',
  'max-params',
  'sonarjs/cognitive-complexity'
]);

const COMPACT_STYLE_RULE = 'sonarjs/no-unenclosed-multiline-block';
const COMPACT_STYLE_MESSAGE = /^This statement will not be executed/;

function effectiveSeverity(message) {
  if (message.ruleId === COMPACT_STYLE_RULE && COMPACT_STYLE_MESSAGE.test(message.message)) return 1;
  return message.severity;
}

const TOOL_PACKAGES = {
  eslint: 'eslint',
  eslint_js: '@eslint/js',
  html_validate: 'html-validate',
  stylelint: 'stylelint',
  postcss_html: 'postcss-html',
  jscpd: 'jscpd',
  prettier: 'prettier',
  axe_core: 'axe-core'
};

function round(value, digits = 2) {
  if (!Number.isFinite(value)) return null;
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function toolVersions() {
  const versions = {};
  for (const [key, name] of Object.entries(TOOL_PACKAGES)) {
    try {
      const file = require.resolve(name + '/package.json');
      versions[key] = JSON.parse(readFileSync(file, 'utf8')).version;
    } catch {
      versions[key] = null;
    }
  }
  return versions;
}

function countSloc(code) {
  let sloc = 0;
  let block = false;
  for (const raw of code.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    if (block) {
      if (line.includes('*/')) block = false;
      continue;
    }
    if (line.startsWith('<!--')) {
      if (!line.includes('-->')) block = true;
      continue;
    }
    if (line.startsWith('/*')) {
      if (!line.includes('*/')) block = true;
      continue;
    }
    if (line.startsWith('//')) continue;
    sloc++;
  }
  return sloc;
}

function normalizeMessage(tool, message) {
  return {
    tool,
    rule: message.ruleId || message.rule || null,
    severity: message.severity === 2 || message.severity === 'error' ? 'error' : 'warning',
    message: String(message.message || message.text || '').slice(0, 400),
    line: message.line || null,
    column: message.column || null
  };
}

async function lintJavaScript(code) {
  const eslint = new ESLint({
    cwd: ROOT,
    overrideConfigFile: ESLINT_CONFIG,
    errorOnUnmatchedPattern: false,
    warnIgnored: false
  });
  const results = await eslint.lintText(code, { filePath: VIRTUAL_FILE });
  const messages = [];
  let errors = 0;
  let warnings = 0;
  let fatal = 0;
  const byRule = {};
  for (const result of results) {
    for (const message of result.messages) {
      if (message.fatal) fatal++;
      const severity = effectiveSeverity(message);
      if (severity === 2) errors++;
      else warnings++;
      const rule = message.ruleId || '(ohne Regel)';
      byRule[rule] = (byRule[rule] || 0) + 1;
      messages.push(normalizeMessage('eslint', { ...message, severity }));
    }
  }
  return { errors, warnings, fatal, byRule, messages };
}

async function validateHtml(code, filename) {
  const validator = new HtmlValidate(HTML_CONFIG);
  const report = await validator.validateString(code, filename);
  const messages = [];
  let errors = 0;
  let warnings = 0;
  for (const result of report.results || []) {
    for (const message of result.messages || []) {
      if (message.severity === 2) errors++;
      else warnings++;
      messages.push(normalizeMessage('html', message));
    }
  }
  return { errors, warnings, messages };
}

async function validateCss(code, filename) {
  const result = await stylelint.lint({
    code,
    codeFilename: filename,
    customSyntax: 'postcss-html',
    config: STYLELINT_CONFIG,
    configBasedir: ROOT,
    ignoreDisables: true
  });
  const messages = [];
  let errors = 0;
  let warnings = 0;
  for (const file of result.results || []) {
    for (const warning of file.warnings || []) {
      if (warning.severity === 'error') errors++;
      else warnings++;
      messages.push(normalizeMessage('css', warning));
    }
    for (const parseError of file.parseErrors || []) {
      errors++;
      messages.push(normalizeMessage('css', {
        ruleId: '(parse)',
        severity: 2,
        message: parseError.text,
        line: parseError.line,
        column: parseError.column
      }));
    }
  }
  return { errors, warnings, messages };
}

async function checkFormat(code) {
  try {
    return { ok: await prettier.check(code, { parser: 'html' }), error: null };
  } catch (err) {
    return { ok: null, error: String(err.message || err).slice(0, 300) };
  }
}

function checkDuplication(filePath) {
  const output = mkdtempSync(path.join(tmpdir(), 'llmbench-jscpd-'));
  try {
    const result = spawnSync(process.execPath, [
      JSCPD_CLI,
      filePath,
      '--min-lines', '5',
      '--min-tokens', '50',
      '--reporters', 'json',
      '--output', output,
      '--silent'
    ], {
      encoding: 'utf8',
      timeout: 20000,
      maxBuffer: 10 * 1024 * 1024
    });
    let report = null;
    try {
      report = JSON.parse(readFileSync(path.join(output, 'jscpd-report.json'), 'utf8'));
    } catch {
      report = null;
    }
    if (!report) {
      return {
        percent: null,
        clones: null,
        duplicated_lines: null,
        lines: null,
        error: (result.stderr || result.error?.message || 'jscpd ohne Bericht').slice(0, 300)
      };
    }
    const total = report.statistics?.total || {};
    return {
      percent: round(total.percentage || 0),
      clones: total.clones || 0,
      duplicated_lines: total.duplicatedLines || 0,
      lines: total.lines || 0,
      error: null
    };
  } finally {
    rmSync(output, { recursive: true, force: true });
  }
}

function complexityFromMessages(messages) {
  let maxCyclomatic = 0;
  let maxCognitive = 0;
  let maxFunctionLines = 0;
  let maxParams = 0;
  let maxDepth = 0;
  for (const message of messages) {
    const rule = message.rule;
    if (rule === 'complexity') {
      const value = Number((message.message.match(/complexity of (\d+)/) || [])[1] || 0);
      maxCyclomatic = Math.max(maxCyclomatic, value);
    } else if (rule === 'sonarjs/cognitive-complexity') {
      const value = Number((message.message.match(/from (\d+)/) || [])[1] || 0);
      maxCognitive = Math.max(maxCognitive, value);
    } else if (rule === 'max-lines-per-function') {
      const value = Number((message.message.match(/\((\d+)\)/) || [])[1] || 0);
      maxFunctionLines = Math.max(maxFunctionLines, value);
    } else if (rule === 'max-params') {
      const value = Number((message.message.match(/\((\d+)\)/) || [])[1] || 0);
      maxParams = Math.max(maxParams, value);
    } else if (rule === 'max-depth') {
      const value = Number((message.message.match(/\((\d+)\)/) || [])[1] || 0);
      maxDepth = Math.max(maxDepth, value);
    }
  }
  return {
    max_cyclomatic: maxCyclomatic,
    max_cognitive: maxCognitive,
    max_function_lines: maxFunctionLines,
    max_params: maxParams,
    max_depth: maxDepth,
    warnings: messages.filter(message => COMPLEXITY_RULES.has(message.rule)).length
  };
}

async function main() {
  const filePath = process.argv[2];
  if (!filePath) {
    console.log(JSON.stringify({ ok: false, error: 'Aufruf: node quality.mjs <candidate.html>' }));
    process.exit(1);
  }
  let code;
  try {
    code = readFileSync(filePath, 'utf8');
  } catch (err) {
    console.log(JSON.stringify({ ok: false, error: String(err.message || err) }));
    process.exit(1);
  }

  const toolErrors = [];
  let eslint = { errors: 0, warnings: 0, fatal: 0, byRule: {}, messages: [] };
  let html = { errors: 0, warnings: 0, messages: [] };
  let css = { errors: 0, warnings: 0, messages: [] };
  let format = { ok: null, error: null };
  let duplication = { percent: null, clones: null, duplicated_lines: null, lines: null, error: null };

  try {
    eslint = await lintJavaScript(code);
  } catch (err) {
    toolErrors.push('ESLint: ' + String(err.message || err));
  }
  try {
    html = await validateHtml(code, path.basename(filePath));
  } catch (err) {
    toolErrors.push('HTML-Validate: ' + String(err.message || err));
  }
  try {
    css = await validateCss(code, path.basename(filePath));
  } catch (err) {
    toolErrors.push('Stylelint: ' + String(err.message || err));
  }
  format = await checkFormat(code);
  duplication = checkDuplication(filePath);

  const messages = [
    ...eslint.messages,
    ...html.messages,
    ...css.messages
  ];
  const securityFindings = eslint.messages.filter(message =>
    message.rule && (message.rule.startsWith('no-unsanitized/') || SECURITY_RULES.has(message.rule))
  );
  const securityHigh = securityFindings.filter(message => message.severity === 'error').length;
  const securityMedium = securityFindings.length - securityHigh;
  const totals = {
    errors: eslint.errors + html.errors + css.errors,
    warnings: eslint.warnings + html.warnings + css.warnings
  };
  const sloc = countSloc(code);
  const basisLines = Math.max(sloc, 60);
  const weighted = totals.errors * 4 + totals.warnings * 0.5 + securityHigh * 8 + securityMedium * 4;
  const density = sloc > 0 ? (weighted / basisLines) * 1000 : 0;
  const staticScore = sloc > 0 ? Math.round(100 * Math.max(0, 1 - density / 120)) : 0;
  const securityScore = Math.round(Math.max(0, 100 - securityHigh * 15 - securityMedium * 5));
  const critical = toolErrors.length > 0;
  const report = {
    ok: !critical,
    schema: 1,
    sloc,
    totals,
    density: {
      weighted: round(weighted),
      weighted_per_kloc: round(density),
      errors_per_kloc: sloc > 0 ? round((totals.errors / sloc) * 1000) : null,
      warnings_per_kloc: sloc > 0 ? round((totals.warnings / sloc) * 1000) : null,
      basis_lines: basisLines
    },
    eslint,
    html,
    css,
    security: {
      high: securityHigh,
      medium: securityMedium,
      findings: securityFindings.slice(0, 10)
    },
    complexity: complexityFromMessages(eslint.messages),
    duplication,
    format,
    scores: {
      static: critical ? null : staticScore,
      security: critical ? null : securityScore
    },
    score_basis: {
      error_weight: 4,
      warning_weight: 0.5,
      security_high_weight: 8,
      security_medium_weight: 4,
      density_divisor: 120,
      min_lines: 60
    },
    messages: messages.slice(0, 40),
    tool_errors: toolErrors,
    tool_versions: toolVersions()
  };
  console.log(JSON.stringify(report));
}

main().catch(err => {
  console.log(JSON.stringify({ ok: false, error: String(err.message || err) }));
  process.exit(1);
});
