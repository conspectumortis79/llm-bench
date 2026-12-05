<?php

require __DIR__ . '/sheet_tests_php.php';

$candidate = $argv[1];
$phase = isset($argv[2]) ? (int) $argv[2] : 1;
$names = array_keys(sheet_tests_p1());
if ($phase >= 2) {
    $names = array_merge($names, array_keys(sheet_tests_p2()));
}
$passed = 0;
$failures = [];
$errors = [];
foreach ($names as $name) {
    $cmd = escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg(__DIR__ . '/php_single.php') . ' ' . escapeshellarg($candidate) . ' ' . escapeshellarg($name);
    $out = shell_exec($cmd . ' 2>&1');
    $row = json_decode((string) $out, true);
    if (is_array($row) && !empty($row['ok'])) {
        $passed++;
    } else {
        $failures[] = $name;
        if (is_array($row) && !empty($row['error'])) {
            $errors[] = $name . ': ' . $row['error'];
        } elseif (!is_array($row)) {
            $errors[] = $name . ': ' . substr((string) $out, -200);
        }
    }
}
echo json_encode(['passed' => $passed, 'total' => count($names), 'failures' => $failures, 'errors' => array_slice($errors, 0, 6)]);