<?php

function check(bool $cond): void
{
    if (!$cond) {
        throw new Exception('assertion failed');
    }
}

function same(mixed $a, mixed $b): bool
{
    if (is_numeric($a) && is_numeric($b)) {
        return abs((float) $a - (float) $b) <= 1e-9;
    }
    return $a === $b;
}

function sheet_tests_p1(): array
{
    return [
        'plain' => function () {
            $s = new Sheet();
            $s->set('A1', 5);
            check(same($s->get('A1'), 5));
        },
        'formula_ref' => function () {
            $s = new Sheet();
            $s->set('A1', 2);
            $s->set('B1', '=A1*3');
            check(same($s->get('B1'), 6));
        },
        'chain_recalc' => function () {
            $s = new Sheet();
            $s->set('A1', 1);
            $s->set('B1', '=A1+1');
            $s->set('C1', '=B1+1');
            $s->set('A1', 5);
            check(same($s->get('B1'), 6) && same($s->get('C1'), 7));
        },
        'sum' => function () {
            $s = new Sheet();
            foreach ([1, 2, 3] as $i => $v) {
                $s->set('A' . ($i + 1), $v);
            }
            $s->set('B1', '=SUM(A1,A2,A3)');
            check(same($s->get('B1'), 6));
        },
        'avg' => function () {
            $s = new Sheet();
            foreach ([1, 2, 3] as $i => $v) {
                $s->set('A' . ($i + 1), $v);
            }
            $s->set('B1', '=AVG(A1,A2,A3)');
            check(same($s->get('B1'), 2));
        },
        'precedence' => function () {
            $s = new Sheet();
            $s->set('A1', '=2+3*4');
            check(same($s->get('A1'), 14));
        },
        'parens' => function () {
            $s = new Sheet();
            $s->set('A1', '=(2+3)*4');
            check(same($s->get('A1'), 20));
        },
        'div0' => function () {
            $s = new Sheet();
            $s->set('A1', '=1/0');
            check(same($s->get('A1'), '#DIV0!'));
        },
        'ref_empty' => function () {
            $s = new Sheet();
            $s->set('A1', '=A9+1');
            check(same($s->get('A1'), 1));
        },
        'cycle_direct' => function () {
            $s = new Sheet();
            $s->set('A1', '=A1+1');
            check(same($s->get('A1'), '#CYCLE!'));
        },
        'cycle_indirect' => function () {
            $s = new Sheet();
            $s->set('A1', '=B1');
            $s->set('B1', '=C1');
            $s->set('C1', '=A1');
            check(same($s->get('A1'), '#CYCLE!') && same($s->get('B1'), '#CYCLE!') && same($s->get('C1'), '#CYCLE!'));
        },
        'overwrite' => function () {
            $s = new Sheet();
            $s->set('A1', '=1+1');
            $s->set('A1', 9);
            check(same($s->get('A1'), 9));
        },
        'case_insensitive' => function () {
            $s = new Sheet();
            $s->set('a1', 4);
            $s->set('B1', '=a1*2');
            check(same($s->get('A1'), 4) && same($s->get('B1'), 8));
        },
        'negative' => function () {
            $s = new Sheet();
            $s->set('A1', '=-3+1');
            check(same($s->get('A1'), -2));
        },
    ];
}

function sheet_tests_p2(): array
{
    return [
        'range_sum' => function () {
            $s = new Sheet();
            for ($i = 1; $i <= 5; $i++) {
                $s->set('A' . $i, $i);
            }
            $s->set('B1', '=SUM(A1:A5)');
            check(same($s->get('B1'), 15));
        },
        'range_recalc' => function () {
            $s = new Sheet();
            for ($i = 1; $i <= 5; $i++) {
                $s->set('A' . $i, $i);
            }
            $s->set('B1', '=SUM(A1:A5)');
            $s->set('A3', 10);
            check(same($s->get('B1'), 22));
        },
        'range_twice' => function () {
            $s = new Sheet();
            for ($i = 1; $i <= 5; $i++) {
                $s->set('A' . $i, $i);
            }
            $s->set('B1', '=SUM(A1:A5)');
            check(same($s->get('B1'), 15) && same($s->get('B1'), 15));
        },
        'if_true' => function () {
            $s = new Sheet();
            $s->set('A1', '=IF(2>1,10,20)');
            check(same($s->get('A1'), 10));
        },
        'if_false' => function () {
            $s = new Sheet();
            $s->set('A1', '=IF(2<1,10,20)');
            check(same($s->get('A1'), 20));
        },
        'if_ge' => function () {
            $s = new Sheet();
            $s->set('A1', '=IF(3>=3,1,2)');
            check(same($s->get('A1'), 1));
        },
        'float_eq' => function () {
            $s = new Sheet();
            $s->set('A1', '=IF(0.1+0.2=0.3,1,2)');
            check(same($s->get('A1'), 1));
        },
        'range_cycle' => function () {
            $s = new Sheet();
            $s->set('A1', '=SUM(B1:B2)');
            $s->set('B1', '=A1');
            $s->set('B2', 1);
            check(same($s->get('A1'), '#CYCLE!'));
        },
    ];
}

function sheet_bug_probes(): array
{
    return [
        'static_memo' => function () {
            $a = new Sheet();
            $b = new Sheet();
            $a->set('A1', 1);
            check(same($b->get('A1'), 0));
        },
        'ref_closure' => function () {
            $s = new Sheet();
            $s->set('A1', 1);
            $s->set('B1', '=A1+1');
            $s->set('C1', '=B1+1');
            check(same($s->get('B1'), 2) && same($s->get('C1'), 3));
            $s->set('A1', 5);
            check(same($s->get('B1'), 6));
            check(same($s->get('C1'), 7));
        },
        'indirect_cycle' => sheet_tests_p1()['cycle_indirect'],
        'consume_cache' => function () {
            $s = new Sheet();
            for ($i = 1; $i <= 5; $i++) {
                $s->set('A' . $i, $i);
            }
            $s->set('C1', '=SUM(A1:A5)+A1');
            check(same($s->get('C1'), 16));
            $s->set('A1', 2);
            check(same($s->get('C1'), 18));
        },
        'float_eq' => sheet_tests_p2()['float_eq'],
        'range_stale' => function () {
            $s = new Sheet();
            for ($i = 1; $i <= 5; $i++) {
                $s->set('A' . $i, $i);
            }
            $s->set('B1', '=SUM(A1:A5)');
            check(same($s->get('B1'), 15));
            $s->set('A3', 10);
            check(same($s->get('B1'), 22));
        },
    ];
}