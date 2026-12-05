<?php

ini_set('display_errors', '0');
error_reporting(E_ALL & ~E_DEPRECATED);

require $argv[1];
require __DIR__ . '/sheet_tests_php.php';

$name = $argv[2];
$all = sheet_tests_p1() + sheet_tests_p2() + sheet_bug_probes();
if (!isset($all[$name])) {
    echo json_encode(['ok' => false, 'error' => 'unknown test ' . $name]);
    exit(0);
}
try {
    $all[$name]();
    echo json_encode(['ok' => true, 'error' => null]);
} catch (Throwable $e) {
    echo json_encode(['ok' => false, 'error' => get_class($e) . ': ' . $e->getMessage()]);
}