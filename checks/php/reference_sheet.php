<?php

class SheetError extends Exception
{
}

class Sheet
{
    private array $cells = [];
    private array $memo = [];

    public function set(string $cell, mixed $value): void
    {
        $this->cells[strtoupper($cell)] = $value;
        $this->memo = [];
    }

    public function get(string $cell): mixed
    {
        return $this->evalCell(strtoupper($cell), []);
    }

    private function evalCell(string $cell, array $visiting): mixed
    {
        if (array_key_exists($cell, $this->memo)) {
            return $this->memo[$cell];
        }
        if (in_array($cell, $visiting, true)) {
            return '#CYCLE!';
        }
        $raw = $this->cells[$cell] ?? 0;
        if (is_string($raw) && str_starts_with($raw, '=')) {
            $visiting[] = $cell;
            try {
                $value = $this->evalExpr(substr($raw, 1), $visiting);
            } catch (SheetError $e) {
                $value = '#ERROR!';
            } catch (DivisionByZeroError $e) {
                $value = '#DIV0!';
            }
        } else {
            $value = $raw;
        }
        $this->memo[$cell] = $value;
        return $value;
    }

    private function tokenize(string $text): array
    {
        $tokens = [];
        $offset = 0;
        $pattern = '/\s*(>=|<=|<>|[A-Za-z]+[0-9]+:[A-Za-z]+[0-9]+|[A-Za-z]+[0-9]+|[0-9]*\.?[0-9]+|[A-Za-z_]+|.)/';
        while ($offset < strlen($text)) {
            if (!preg_match($pattern, $text, $m, 0, $offset)) {
                throw new SheetError('lex');
            }
            $tok = $m[1];
            $offset += strlen($m[0]);
            if ($tok === '' || ctype_space($tok)) {
                continue;
            }
            $tokens[] = ctype_alpha($tok[0]) ? strtoupper($tok) : $tok;
        }
        return $tokens;
    }

    private function evalExpr(string $text, array $visiting): mixed
    {
        $tokens = $this->tokenize($text);
        $pos = 0;
        $peek = function () use (&$pos, $tokens) {
            return $tokens[$pos] ?? null;
        };
        $take = function () use (&$pos, $tokens) {
            return $tokens[$pos++];
        };
        $parseAtom = function () use (&$pos, &$parseAtom, &$parseAdd, &$parseCompare, $peek, $take, $visiting) {
            $tok = $take();
            if ($tok === '(') {
                $value = $parseCompare();
                if ($take() !== ')') {
                    throw new SheetError('paren');
                }
                return $value;
            }
            if ($tok === '-') {
                return $this->arith(0, '-', $parseAtom());
            }
            if ($tok === null) {
                throw new SheetError('eof');
            }
            if (preg_match('/^[A-Z]+[0-9]+:[A-Z]+[0-9]+$/', $tok)) {
                $out = [];
                foreach ($this->splitRange($tok) as $c) {
                    $out[] = $this->evalCell($c, $visiting);
                }
                return $out;
            }
            if (preg_match('/^[A-Z]+[0-9]+$/', $tok)) {
                return $this->evalCell($tok, $visiting);
            }
            if (preg_match('/^[0-9]*\.?[0-9]+$/', $tok)) {
                return (float) $tok;
            }
            if (in_array($tok, ['SUM', 'AVG', 'IF'], true)) {
                if ($take() !== '(') {
                    throw new SheetError('call');
                }
                $args = [];
                if ($peek() !== ')') {
                    while (true) {
                        $args[] = $parseCompare();
                        if ($peek() !== ',') {
                            break;
                        }
                        $take();
                    }
                }
                if ($take() !== ')') {
                    throw new SheetError('call');
                }
                return $this->call($tok, $args);
            }
            throw new SheetError('token');
        };
        $parseMul = function () use (&$parseMul, $parseAtom, $peek, $take) {
            $left = $parseAtom();
            while (in_array($peek(), ['*', '/'], true)) {
                $op = $take();
                $left = $this->arith($left, $op, $parseAtom());
            }
            return $left;
        };
        $parseAdd = function () use (&$parseAdd, $parseMul, $peek, $take) {
            $left = $parseMul();
            while (in_array($peek(), ['+', '-'], true)) {
                $op = $take();
                $left = $this->arith($left, $op, $parseMul());
            }
            return $left;
        };
        $parseCompare = function () use (&$parseCompare, $parseAdd, $peek, $take) {
            $left = $parseAdd();
            while (in_array($peek(), ['>', '<', '>=', '<=', '=', '<>'], true)) {
                $op = $take();
                $left = $this->compare($left, $op, $parseAdd());
            }
            return $left;
        };
        $value = $parseCompare();
        if ($pos !== count($tokens)) {
            throw new SheetError('trailing');
        }
        return $value;
    }

    private function splitRange(string $ref): array
    {
        [$a, $b] = explode(':', $ref);
        preg_match('/^([A-Z]+)([0-9]+)$/', $a, $ma);
        preg_match('/^([A-Z]+)([0-9]+)$/', $b, $mb);
        $cells = [];
        for ($ci = $this->colIndex($ma[1]); $ci <= $this->colIndex($mb[1]); $ci++) {
            for ($ri = (int) $ma[2]; $ri <= (int) $mb[2]; $ri++) {
                $name = '';
                $n = $ci;
                while ($n > 0) {
                    $n--;
                    $name = chr(65 + ($n % 26)) . $name;
                    $n = intdiv($n, 26);
                }
                $cells[] = $name . $ri;
            }
        }
        return $cells;
    }

    private function colIndex(string $col): int
    {
        $value = 0;
        for ($i = 0; $i < strlen($col); $i++) {
            $value = $value * 26 + (ord($col[$i]) - 64);
        }
        return $value;
    }

    private function call(string $name, array $args): mixed
    {
        if ($name === 'IF') {
            if (count($args) !== 3) {
                throw new SheetError('if');
            }
            return $args[0] ? $args[1] : $args[2];
        }
        $values = [];
        foreach ($args as $arg) {
            if (is_array($arg)) {
                foreach ($arg as $v) {
                    $values[] = $v;
                }
            } else {
                $values[] = $arg;
            }
        }
        foreach ($values as $v) {
            if (is_string($v)) {
                return $v;
            }
        }
        if ($name === 'SUM') {
            return array_sum($values);
        }
        if ($name === 'AVG') {
            if (!$values) {
                throw new SheetError('avg');
            }
            return array_sum($values) / count($values);
        }
        throw new SheetError('fn');
    }

    private function arith(mixed $left, string $op, mixed $right): mixed
    {
        if (is_array($left) || is_array($right)) {
            throw new SheetError('range-arith');
        }
        foreach ([$left, $right] as $v) {
            if (is_string($v)) {
                return $v;
            }
        }
        if ($op === '+') {
            return $left + $right;
        }
        if ($op === '-') {
            return $left - $right;
        }
        if ($op === '*') {
            return $left * $right;
        }
        if ($right == 0) {
            return '#DIV0!';
        }
        return $left / $right;
    }

    private function compare(mixed $left, string $op, mixed $right): mixed
    {
        foreach ([$left, $right] as $v) {
            if (is_string($v)) {
                return $v;
            }
        }
        $close = abs($left - $right) <= max(1e-9 * max(abs($left), abs($right)), 1e-12);
        if ($op === '=') {
            return $close;
        }
        if ($op === '<>') {
            return !$close;
        }
        if ($op === '>') {
            return $left > $right;
        }
        if ($op === '<') {
            return $left < $right;
        }
        if ($op === '>=') {
            return $left >= $right || $close;
        }
        return $left <= $right || $close;
    }
}