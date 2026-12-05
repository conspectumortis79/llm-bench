import js from '@eslint/js';
import globals from 'globals';
import html from 'eslint-plugin-html';
import noUnsanitized from 'eslint-plugin-no-unsanitized';
import sonarjs from 'eslint-plugin-sonarjs';

export default [
  {
    linterOptions: {
      noInlineConfig: true,
      reportUnusedDisableDirectives: 'warn'
    }
  },
  js.configs.recommended,
  sonarjs.configs.recommended,
  noUnsanitized.configs.recommended,
  {
    files: ['**/*.html'],
    plugins: { html },
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType: 'script',
      globals: { ...globals.browser }
    },
    rules: {
      'no-undef': 'off',
      'no-unused-vars': ['warn', {
        args: 'after-used',
        argsIgnorePattern: '^_',
        varsIgnorePattern: '^(setup|draw)$'
      }],
      'no-eval': 'error',
      'no-implied-eval': 'error',
      'no-new-func': 'error',
      complexity: ['warn', 20],
      'max-depth': ['warn', 5],
      'max-lines-per-function': ['warn', {
        max: 120,
        skipBlankLines: true,
        skipComments: true
      }],
      'max-params': ['warn', 7],
      'max-nested-callbacks': ['warn', 4],
      'sonarjs/cognitive-complexity': ['warn', 25],
      'sonarjs/no-duplicate-string': 'off',
      'sonarjs/no-identical-functions': 'off',
      'sonarjs/no-nested-conditional': 'off',
      'sonarjs/no-nested-functions': 'off'
    }
  }
];
