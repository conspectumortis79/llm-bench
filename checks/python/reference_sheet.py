import math
import re

CELL = re.compile(r"^[A-Z]+[0-9]+$")
RANGE = re.compile(r"^([A-Z]+[0-9]+):([A-Z]+[0-9]+)$")
TOKEN = re.compile(r"\s*(>=|<=|<>|[A-Za-z]+[0-9]+:[A-Za-z]+[0-9]+|[A-Za-z]+[0-9]+|[0-9]*\.?[0-9]+|[A-Za-z_]+|.)")


class SheetError(Exception):
    pass


def col_index(col):
    value = 0
    for ch in col:
        value = value * 26 + (ord(ch) - 64)
    return value


def split_range(ref):
    match = RANGE.match(ref)
    a, b = match.group(1), match.group(2)
    ca, ra = re.match(r"([A-Z]+)([0-9]+)", a).groups()
    cb, rb = re.match(r"([A-Z]+)([0-9]+)", b).groups()
    cells = []
    for ci in range(col_index(ca), col_index(cb) + 1):
        for ri in range(int(ra), int(rb) + 1):
            name = ""
            n = ci
            while n:
                n, rem = divmod(n - 1, 26)
                name = chr(65 + rem) + name
            cells.append(name + str(ri))
    return cells


class Sheet:
    def __init__(self):
        self.cells = {}
        self.memo = {}

    def set(self, cell, value):
        self.cells[cell.upper()] = value
        self.memo = {}

    def get(self, cell):
        return self._eval_cell(cell.upper(), set())

    def _eval_cell(self, cell, visiting):
        if cell in self.memo:
            return self.memo[cell]
        if cell in visiting:
            return "#CYCLE!"
        raw = self.cells.get(cell, 0)
        if isinstance(raw, str) and raw.startswith("="):
            visiting = visiting | {cell}
            try:
                value = self._eval_expr(raw[1:], visiting)
            except SheetError:
                value = "#ERROR!"
            except ZeroDivisionError:
                value = "#DIV0!"
        else:
            value = raw
        self.memo[cell] = value
        return value

    def _eval_expr(self, text, visiting):
        tokens = self._tokenize(text)
        pos = 0

        def peek():
            return tokens[pos] if pos < len(tokens) else None

        def take():
            nonlocal pos
            tok = tokens[pos]
            pos += 1
            return tok

        def parse_compare():
            left = parse_add()
            while peek() in (">", "<", ">=", "<=", "=", "<>"):
                op = take()
                right = parse_add()
                left = self._compare(left, op, right)
            return left

        def parse_add():
            left = parse_mul()
            while peek() in ("+", "-"):
                op = take()
                right = parse_mul()
                left = self._arith(left, op, right)
            return left

        def parse_mul():
            left = parse_atom()
            while peek() in ("*", "/"):
                op = take()
                right = parse_atom()
                left = self._arith(left, op, right)
            return left

        def parse_atom():
            tok = take()
            if tok == "(":
                value = parse_compare()
                if take() != ")":
                    raise SheetError("paren")
                return value
            if tok == "-":
                return self._arith(0, "-", parse_atom())
            if tok is None:
                raise SheetError("eof")
            if RANGE.match(tok):
                return [self._eval_cell(c, visiting) for c in split_range(tok)]
            if CELL.match(tok):
                return self._eval_cell(tok, visiting)
            if re.match(r"^[0-9]*\.?[0-9]+$", tok):
                return float(tok)
            if tok.upper() in ("SUM", "AVG", "IF"):
                if take() != "(":
                    raise SheetError("call")
                args = []
                if peek() != ")":
                    while True:
                        args.append(parse_compare())
                        if peek() != ",":
                            break
                        take()
                if take() != ")":
                    raise SheetError("call")
                return self._call(tok.upper(), args)
            raise SheetError("token")

        value = parse_compare()
        if pos != len(tokens):
            raise SheetError("trailing")
        return value

    def _tokenize(self, text):
        tokens = []
        rest = text
        while rest.strip():
            match = TOKEN.match(rest)
            if not match:
                raise SheetError("lex")
            tok = match.group(1)
            rest = rest[match.end():]
            tokens.append(tok.upper() if re.match(r"^[A-Za-z]", tok) else tok)
        return tokens

    def _flat(self, args):
        out = []
        for arg in args:
            if isinstance(arg, list):
                out.extend(arg)
            else:
                out.append(arg)
        return out

    def _call(self, name, args):
        if name == "IF":
            if len(args) != 3:
                raise SheetError("if")
            return args[1] if args[0] else args[2]
        values = self._flat(args)
        for value in values:
            if isinstance(value, str):
                return value
        if name == "SUM":
            return sum(values)
        if name == "AVG":
            if not values:
                raise SheetError("avg")
            return sum(values) / len(values)
        raise SheetError("fn")

    def _arith(self, left, op, right):
        if isinstance(left, list) or isinstance(right, list):
            raise SheetError("range-arith")
        for value in (left, right):
            if isinstance(value, str):
                return value
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if right == 0:
            return "#DIV0!"
        return left / right

    def _compare(self, left, op, right):
        for value in (left, right):
            if isinstance(value, str):
                return value
        if op == "=":
            return math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-12)
        if op == "<>":
            return not math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-12)
        if op == ">":
            return left > right
        if op == "<":
            return left < right
        if op == ">=":
            return left >= right or math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-12)
        return left <= right or math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-12)