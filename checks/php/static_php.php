<?php

$path = $argv[1];
$code = file_get_contents($path);
$messages = [];
$securityHigh = 0;
$securityMedium = 0;

$add = function (string $rule, string $severity, int $line, string $message) use (&$messages, &$securityHigh, &$securityMedium) {
    $messages[] = ['tool' => 'php', 'rule' => $rule, 'severity' => $severity, 'line' => $line, 'message' => $message];
    if (str_starts_with($rule, 'security/')) {
        if ($severity === 'error') {
            $securityHigh++;
        } else {
            $securityMedium++;
        }
    }
};

$lint = shell_exec(escapeshellarg(PHP_BINARY) . ' -l ' . escapeshellarg($path) . ' 2>&1');
$syntaxOk = is_string($lint) && str_contains($lint, 'No syntax errors');
if (!$syntaxOk) {
    $line = 1;
    if (preg_match('/on line (\d+)/', (string) $lint, $m)) {
        $line = (int) $m[1];
    }
    $add('syntax', 'error', $line, trim(preg_replace('/\s+/', ' ', (string) $lint)));
}

$sloc = 0;
foreach (explode("\n", $code) as $line) {
    $t = trim($line);
    if ($t !== '' && !str_starts_with($t, '//') && !str_starts_with($t, '#') && !str_starts_with($t, '*') && !str_starts_with($t, '/*')) {
        $sloc++;
    }
}

$functions = [];
if ($syntaxOk) {
    $tokens = token_get_all($code);
    $count = count($tokens);
    $nextSig = function (int $idx) use ($tokens, $count) {
        $idx++;
        while ($idx < $count && is_array($tokens[$idx]) && in_array($tokens[$idx][0], [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true)) {
            $idx++;
        }
        return $tokens[$idx] ?? null;
    };
    $prevSig = function (int $idx) use ($tokens) {
        $idx--;
        while ($idx >= 0 && is_array($tokens[$idx]) && in_array($tokens[$idx][0], [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true)) {
            $idx--;
        }
        return $tokens[$idx] ?? null;
    };
    for ($i = 0; $i < $count; $i++) {
        $tok = $tokens[$i];
        if (!is_array($tok)) {
            continue;
        }
        if ($tok[0] === T_STATIC) {
            $prev = $prevSig($i);
            if (is_array($prev) && in_array($prev[0], [T_PRIVATE, T_PROTECTED, T_PUBLIC, T_VAR], true)) {
                $add('static-state', 'warning', $tok[2], 'Static property shares state across instances');
            }
        }
        if ($tok[0] === T_IS_EQUAL || $tok[0] === T_IS_NOT_EQUAL) {
            $n = $nextSig($i);
            if (is_array($n) && $n[0] === T_STRING && strtolower($n[1]) === 'null') {
                $add('none-compare', 'warning', $tok[2], 'Use === null / !== null instead of == / !=');
            }
        }
        if ($tok[0] === T_CATCH) {
            $k2 = $i;
            while ($k2 < $count && $tokens[$k2] !== '{') {
                $k2++;
            }
            if ($nextSig($k2) === '}') {
                $add('swallowed-exception', 'warning', $tok[2], 'Empty catch block swallows errors');
            }
        }
        if ($tok[0] === T_EVAL) {
            $add('security/dynamic-exec', 'error', $tok[2], 'Dynamic code execution via eval()');
        }
        if ($tok[0] === T_STRING && in_array(strtolower($tok[1]), ['system', 'exec', 'shell_exec', 'passthru', 'popen', 'proc_open'], true)) {
            $add('security/shell-exec', 'error', $tok[2], 'Shell execution via ' . $tok[1] . '()');
        }
        if ($tok[0] === T_STRING && strtolower($tok[1]) === 'unserialize') {
            $add('security/unsafe-deserialize', 'error', $tok[2], 'Unsafe deserialization via unserialize()');
        }
    }
    $useNames = [];
    $stringUses = [];
    for ($i = 0; $i < $count; $i++) {
        $tok = $tokens[$i];
        if (is_array($tok) && $tok[0] === T_STRING) {
            $stringUses[$tok[1]] = true;
        }
    }
    $contexts = [];
    $depth = 0;
    $classes = 0;
    $interfaces = 0;
    $maxMethods = 0;
    $godClasses = 0;
    $fatInterfaces = 0;
    $typeSwitches = 0;
    $globalsUse = 0;
    $newInClass = 0;
    $matchCount = 0;
    $readonlyCount = 0;
    $enumCount = 0;
    $fnTotal = 0;
    $fnTyped = 0;
    $promotion = false;
    $solidMessages = [];
    $solidAdd = function (string $rule, int $line, string $message) use (&$solidMessages) {
        $solidMessages[] = ['tool' => 'php', 'rule' => $rule, 'severity' => 'warning', 'line' => $line, 'message' => $message];
    };
    for ($i = 0; $i < $count; $i++) {
        $tok = $tokens[$i];
        if ($tok === '{') {
            $depth++;
            continue;
        }
        if ($tok === '}') {
            $depth--;
            foreach ($contexts as $ci => $ctx) {
                if ($ctx['depth'] === $depth) {
                    if ($ctx['type'] === 'class') {
                        $maxMethods = max($maxMethods, $ctx['methods']);
                        if ($ctx['methods'] > 8) {
                            $godClasses++;
                            $solidAdd('solid/srp-god-class', $ctx['line'], 'Class has ' . $ctx['methods'] . ' methods (single responsibility)');
                        }
                    } else {
                        if ($ctx['methods'] > 5) {
                            $fatInterfaces++;
                            $solidAdd('solid/isp-fat-interface', $ctx['line'], 'Interface has ' . $ctx['methods'] . ' methods (interface segregation)');
                        }
                    }
                    unset($contexts[$ci]);
                }
            }
            continue;
        }
        if (!is_array($tok)) {
            continue;
        }
        if (in_array($tok[0], [T_CLASS, T_INTERFACE, T_TRAIT], true)) {
            $prev = $prevSig($i);
            if ($tok[0] === T_CLASS && is_array($prev) && $prev[0] === T_NEW) {
                continue;
            }
            if ($tok[0] === T_INTERFACE) {
                $interfaces++;
            } elseif ($tok[0] === T_CLASS) {
                $classes++;
            }
            $contexts[] = ['type' => $tok[0] === T_INTERFACE ? 'interface' : 'class', 'depth' => $depth, 'methods' => 0, 'line' => $tok[2]];
        }
        if ($tok[0] === T_FUNCTION) {
            $fnTotal++;
            $inner = null;
            foreach ($contexts as $ctx) {
                if ($ctx['depth'] === $depth - 1 || $ctx['depth'] === $depth) {
                    $inner = $ctx;
                }
            }
            if ($inner !== null && $depth === $inner['depth'] + 1) {
                $contexts[array_key_last($contexts)]['methods']++;
            }
            $j = $i;
            $sig = '';
            $paren = 0;
            $typedParams = 0;
            $params = 0;
            $hasReturn = false;
            $prevTok = null;
            while ($j < $count && $tokens[$j] !== '{' && $tokens[$j] !== ';') {
                $tj = $tokens[$j];
                if ($tj === '(') {
                    $paren++;
                }
                if ($tj === ')') {
                    $paren--;
                    if ($paren === 0) {
                        $k = $j + 1;
                        while ($k < $count && $tokens[$k] !== '{' && $tokens[$k] !== ';') {
                            if ($tokens[$k] === ':') {
                                $hasReturn = true;
                            }
                            $k++;
                        }
                    }
                }
                if ($paren === 1 && is_array($tj) && $tj[0] === T_VARIABLE) {
                    $params++;
                    if (is_array($prevTok) && !in_array($prevTok[0], [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true)) {
                        $typedParams++;
                    } elseif ($prevTok === '&' || $prevTok === '?') {
                        $typedParams++;
                    }
                }
                if ($paren === 1 && is_array($tj) && in_array($tj[0], [T_PUBLIC, T_PRIVATE, T_PROTECTED, T_READONLY], true)) {
                    $promotion = true;
                }
                if (!is_array($tj) || !in_array($tj[0], [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true)) {
                    $prevTok = $tj;
                }
                $j++;
            }
            if ($hasReturn && ($params === 0 || $typedParams === $params)) {
                $fnTyped++;
            }
        }
        if (in_array($tok[0], [T_SWITCH, T_MATCH], true)) {
            if ($tok[0] === T_MATCH) {
                $matchCount++;
            }
            $j = $i;
            while ($j < $count && $tokens[$j] !== '{') {
                $j++;
            }
            $d2 = 0;
            $arms = 0;
            for ($k = $j; $k < $count; $k++) {
                if ($tokens[$k] === '{') {
                    $d2++;
                }
                if ($tokens[$k] === '}') {
                    $d2--;
                    if ($d2 === 0) {
                        break;
                    }
                }
                if ($d2 === 1 && is_array($tokens[$k]) && in_array($tokens[$k][0], [T_CASE, T_DEFAULT], true)) {
                    $arms++;
                }
            }
            if ($arms > 4) {
                $typeSwitches++;
                $solidAdd('solid/ocp-type-switch', $tok[2], 'Long switch/match chain (' . $arms . ' arms) instead of polymorphism');
            }
        }
        if ($tok[0] === T_GLOBAL || (is_array($tok) && $tok[0] === T_VARIABLE && $tok[1] === '$GLOBALS')) {
            $globalsUse++;
            $solidAdd('solid/dip-globals', $tok[2], 'Global state instead of injected dependencies');
        }
        if ($tok[0] === T_NEW && $contexts) {
            $prev = $prevSig($i);
            $next = $nextSig($i);
            $isThrow = is_array($prev) && $prev[0] === T_THROW;
            $isException = is_array($next) && $next[0] === T_STRING && preg_match('/(Exception|Error|Throwable)$/', $next[1]);
            if (!$isThrow && !$isException) {
                $newInClass++;
                $solidAdd('solid/dip-concrete-new', $tok[2], 'Concrete instantiation inside class instead of injection');
            }
        }
        if ($tok[0] === T_READONLY) {
            $readonlyCount++;
        }
        if ($tok[0] === T_ENUM) {
            $enumCount++;
        }
    }
    $strictTypes = (bool) preg_match('/declare\s*\(\s*strict_types\s*=\s*1\s*\)/', $code);
    $extractUse = preg_match_all('/\bextract\s*\(/', $code);
    $varVars = preg_match_all('/\$\$/', $code);
    $typedCoverage = $fnTotal > 0 ? $fnTyped / $fnTotal : 0.0;
    $solidScore = 100;
    if ($classes <= 1) {
        $solidScore -= 25;
        $solidAdd('solid/srp-single-class', 1, 'Everything in one class/function (single responsibility)');
    }
    $solidScore -= min(50, $godClasses * 25);
    if ($interfaces === 0 && $classes > 1) {
        $solidScore -= 20;
        $solidAdd('solid/dip-no-abstraction', 1, 'No interfaces/abstractions between components');
    }
    $solidScore -= min(30, $fatInterfaces * 15);
    $solidScore -= min(30, $typeSwitches * 15);
    $solidScore -= min(40, $globalsUse * 20);
    $solidScore -= min(30, $newInClass * 10);
    if (!$strictTypes) {
        $solidScore -= 10;
        $solidAdd('modern/strict-types', 1, 'Missing declare(strict_types=1)');
    }
    if ($typedCoverage < 0.8) {
        $solidScore -= 15;
        $solidAdd('modern/untyped', 1, 'Only ' . round($typedCoverage * 100) . '% of functions fully typed');
    }
    $solidScore -= min(20, ($extractUse + $varVars) * 10);
    if ($extractUse) {
        $solidAdd('modern/extract', 1, 'extract() hides variable origin');
    }
    if ($varVars) {
        $solidAdd('modern/variable-variables', 1, 'Variable variables obscure data flow');
    }
    $solidScore = (int) max(0, min(100, $solidScore));
    $solidDetails = [
        'classes' => $classes,
        'interfaces' => $interfaces,
        'max_class_methods' => $maxMethods,
        'god_classes' => $godClasses,
        'fat_interfaces' => $fatInterfaces,
        'type_switches' => $typeSwitches,
        'globals' => $globalsUse,
        'new_in_class' => $newInClass,
        'strict_types' => $strictTypes,
        'typed_coverage' => round($typedCoverage, 2),
        'promotion' => $promotion,
        'match' => $matchCount,
        'readonly' => $readonlyCount,
        'enums' => $enumCount,
        'score' => $solidScore,
    ];
    for ($i = 0; $i < $count; $i++) {
        $tok = $tokens[$i];
        if (!is_array($tok)) {
            continue;
        }
        if ($tok[0] === T_USE) {
            $j = $i + 1;
            $name = '';
            while ($j < $count && $tokens[$j] !== ';' && $tokens[$j] !== '{') {
                if (is_array($tokens[$j]) && in_array($tokens[$j][0], [T_STRING, T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED], true)) {
                    $name = $tokens[$j][1];
                }
                $j++;
            }
            if ($name !== '') {
                $short = basename(str_replace('\\', '/', $name));
                $useNames[$short] = $tok[2];
            }
        }
        if ($tok[0] === T_FUNCTION) {
            $j = $i + 1;
            while ($j < $count && $tokens[$j] !== '(' && $tokens[$j] !== '{') {
                $j++;
            }
            $name = 'closure';
            for ($k = $i + 1; $k < $j; $k++) {
                if (is_array($tokens[$k]) && $tokens[$k][0] === T_STRING) {
                    $name = $tokens[$k][1];
                }
            }
            while ($j < $count && $tokens[$j] !== '{') {
                $j++;
            }
            $depth = 0;
            $complexity = 1;
            $assigned = [];
            $read = [];
            $params = [];
            $inParams = false;
            $loopDepth = 0;
            $loopVars = [];
            for ($k = $j; $k < $count; $k++) {
                $t = $tokens[$k];
                if ($t === '{') {
                    $depth++;
                    continue;
                }
                if ($t === '}') {
                    $depth--;
                    if ($depth === 0) {
                        break;
                    }
                    continue;
                }
                if ($depth === 1 && $t === '(') {
                    $inParams = true;
                }
                if ($inParams && $t === ')') {
                    $inParams = false;
                }
                if (!is_array($t)) {
                    continue;
                }
                if (in_array($t[0], [T_IF, T_FOR, T_FOREACH, T_WHILE, T_CATCH, T_BOOLEAN_AND, T_BOOLEAN_OR, T_COALESCE], true)) {
                    $complexity++;
                }
                if (in_array($t[0], [T_FOR, T_FOREACH, T_WHILE], true)) {
                    $loopDepth++;
                }
                if ($t[0] === T_FOREACH) {
                    $k4 = $k;
                    while ($k4 < $count && $tokens[$k4] !== '{' && $tokens[$k4] !== ';') {
                        if (is_array($tokens[$k4]) && $tokens[$k4][0] === T_AS) {
                            $n4 = $nextSig($k4);
                            if (is_array($n4) && $n4[0] === T_VARIABLE) {
                                $loopVars[$n4[1]] = true;
                            }
                            break;
                        }
                        $k4++;
                    }
                }
                if ($t[0] === T_VARIABLE) {
                    $var = $t[1];
                    if ($inParams) {
                        $params[$var] = true;
                    } elseif ($var !== '$this') {
                        $next = $nextSig($k);
                        if ($next === '=') {
                            $assigned[$var] = $t[2];
                        } else {
                            $read[$var] = true;
                        }
                    }
                }
                if ($t[0] === T_FUNCTION && $loopDepth > 0) {
                    $k2 = $k;
                    while ($k2 < $count && $tokens[$k2] !== '{') {
                        if (is_array($tokens[$k2]) && $tokens[$k2][0] === T_USE) {
                            $k3 = $k2;
                            $refVars = [];
                            $wasAmp = false;
                            while ($k3 < $count && $tokens[$k3] !== ')') {
                                $amp = is_array($tokens[$k3]) ? in_array($tokens[$k3][0], [T_AMPERSAND_FOLLOWED_BY_VAR_OR_VARARG, T_AMPERSAND_NOT_FOLLOWED_BY_VAR_OR_VARARG], true) : $tokens[$k3] === '&';
                                if ($amp) {
                                    $wasAmp = true;
                                } elseif ($wasAmp && is_array($tokens[$k3]) && $tokens[$k3][0] === T_VARIABLE) {
                                    $refVars[$tokens[$k3][1]] = true;
                                    $wasAmp = false;
                                }
                                $k3++;
                            }
                            if (array_intersect_key($refVars, $loopVars)) {
                                $add('ref-closure-in-loop', 'warning', $t[2], 'Closure in loop captures loop variable by reference (late binding)');
                            }
                            break;
                        }
                        $k2++;
                    }
                }
            }
            foreach ($assigned as $var => $line) {
                if (!isset($read[$var]) && !isset($params[$var])) {
                    $add('unused-local', 'warning', $line, "Unused local variable '" . $var . "' in " . $name . '()');
                }
            }
            $functions[] = ['name' => $name, 'line' => $tok[2], 'complexity' => $complexity];
        }
    }
    foreach ($useNames as $short => $line) {
        if (!isset($stringUses[$short])) {
            $add('unused-import', 'warning', $line, "Unused use statement '" . $short . "'");
        }
    }
} else {
    $functions = [];
}

$complexWarnings = 0;
$maxComplexity = 0;
foreach ($functions as $f) {
    $maxComplexity = max($maxComplexity, $f['complexity']);
    if ($f['complexity'] > 10) {
        $complexWarnings++;
        $add('complexity', 'warning', $f['line'], "Function '" . $f['name'] . "' has cyclomatic complexity " . $f['complexity']);
    }
}

$seen = [];
$dups = 0;
$totalLines = 0;
foreach (explode("\n", $code) as $line) {
    $norm = preg_replace('/\s+/', '', $line);
    if (strlen($norm) < 24 || str_starts_with($norm, '//') || str_starts_with($norm, '*')) {
        continue;
    }
    $totalLines++;
    if (isset($seen[$norm])) {
        $dups++;
    } else {
        $seen[$norm] = true;
    }
}

$unique = [];
foreach ($messages as $m) {
    $unique[$m['rule'] . '|' . $m['line']] = $m;
}
$messages = array_values($unique);
$solidScore = $solidScore ?? 0;
$solidDetails = $solidDetails ?? [];
$solidMessages = $solidMessages ?? [];
$errors = 0;
$warnings = 0;
foreach ($messages as $m) {
    if ($m['severity'] === 'error') {
        $errors++;
    } else {
        $warnings++;
    }
}
$basis = max($sloc, 60);
$weighted = $errors * 4 + $warnings * 0.5 + $securityHigh * 8 + $securityMedium * 4;
$density = $sloc > 0 ? ($weighted / $basis) * 1000 : 0;
$staticScore = $sloc > 0 ? (int) round(100 * max(0, 1 - $density / 120)) : 0;

echo json_encode([
    'ok' => true,
    'schema' => 1,
    'sloc' => $sloc,
    'totals' => ['errors' => $errors, 'warnings' => $warnings],
    'density' => [
        'weighted' => round($weighted, 1),
        'weighted_per_kloc' => round($density, 1),
        'errors_per_kloc' => $sloc > 0 ? round($errors / $sloc * 1000, 1) : null,
        'warnings_per_kloc' => $sloc > 0 ? round($warnings / $sloc * 1000, 1) : null,
        'basis_lines' => $basis,
    ],
    'security' => ['high' => $securityHigh, 'medium' => $securityMedium, 'findings' => array_slice(array_values(array_filter($messages, fn($m) => str_starts_with($m['rule'], 'security/'))), 0, 10)],
    'complexity' => ['warnings' => $complexWarnings, 'max' => $maxComplexity, 'functions' => count($functions)],
    'duplication' => ['percent' => $totalLines > 0 ? round(100 * $dups / $totalLines, 1) : 0.0, 'duplicate_lines' => $dups],
    'format' => [],
    'scores' => ['static' => $staticScore, 'security' => (int) round(max(0, 100 - $securityHigh * 15 - $securityMedium * 5)), 'solid' => $solidScore],
    'solid' => $solidDetails,
    'messages' => array_slice(array_merge($messages, $solidMessages), 0, 40),
    'tool_errors' => [],
]);