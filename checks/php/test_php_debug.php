<?php

require __DIR__ . '/sheet_tests_php.php';

$candidate = $argv[1];
$names = array_merge(array_keys(sheet_tests_p1()), array_keys(sheet_tests_p2()));
$passed = 0;
$failures = [];
$errors = [];
$run = function (string $name) use ($candidate) {
    $cmd = escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg(__DIR__ . '/php_single.php') . ' ' . escapeshellarg($candidate) . ' ' . escapeshellarg($name);
    $out = shell_exec($cmd . ' 2>&1');
    $row = json_decode((string) $out, true);
    return is_array($row) ? $row : ['ok' => false, 'error' => substr((string) $out, -200)];
};
foreach ($names as $name) {
    $row = $run($name);
    if (!empty($row['ok'])) {
        $passed++;
    } else {
        $failures[] = $name;
        if (!empty($row['error'])) {
            $errors[] = $name . ': ' . $row['error'];
        }
    }
}
$bugsFixed = [];
foreach (array_keys(sheet_bug_probes()) as $name) {
    $row = $run($name);
    if (!empty($row['ok'])) {
        $bugsFixed[] = $name;
    }
}
echo json_encode([
    'passed' => $passed,
    'total' => count($names),
    'failures' => $failures,
    'errors' => array_slice($errors, 0, 6),
    'bugs_fixed' => $bugsFixed,
    'bugs_total' => count(sheet_bug_probes()),
]);