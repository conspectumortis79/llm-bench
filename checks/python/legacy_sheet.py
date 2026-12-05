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
    def __init__(self, cells={}):
        self.cells = cells
        self.memo = {}
        self.depth = 0

    def set(self, cell, value):
        cell = cell.upper()
        self.cells[cell] = value
        deps = []
        for other, raw in self.cells.items():
            if isinstance(raw, str) and raw.startswith("=") and re.search(r"\b" + cell + r"\b", raw):
                deps.append(other)
        handlers = []
        for dep in deps:
            handlers.append(lambda: self._refresh(dep))
        for handler in handlers:
            handler()

    def _refresh(self, cell):
        self.memo.pop(cell, None)
        self.get(cell)

    def get(self, cell):
        return self._eval_cell(cell.upper(), cell.upper())

    def _eval_cell(self, cell, root):
        if cell in self.memo:
            return self.memo[cell]
        raw = self.cells.get(cell, 0)
        if isinstance(raw, str) and raw.startswith("="):
            if re.search(r"\b" + cell + r"\b", raw[1:]):
                value = "#CYCLE!"
            else:
                self.depth += 1
                try:
                    if self.depth > 64:
                        value = "#ERROR!"
                    else:
                        try:
                            value = self._eval_expr(raw[1:], root)
                        except SheetError:
                            value = "#ERROR!"
                        except ZeroDivisionError:
                            value = "#DIV0!"
                finally:
                    self.depth -= 1
        else:
            value = raw
        self.memo[cell] = value
        return value

    def _eval_expr(self, text, root):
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
                if tok not in self.memo:
                    self.memo[tok] = [self._eval_cell(c, root) for c in split_range(tok)]
                return self.memo[tok]
            if CELL.match(tok):
                return self._eval_cell(tok, root)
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

    def _call(self, name, args):
        if name == "IF":
            if len(args) != 3:
                raise SheetError("if")
            return args[1] if args[0] else args[2]
        if name == "SUM":
            values = args[0] if isinstance(args[0], list) else args
            total = sum(v for v in values if not isinstance(v, str))
            if any(isinstance(v, str) for v in values):
                return next(v for v in values if isinstance(v, str))
            values.clear()
            return total
        if name == "AVG":
            values = args[0] if isinstance(args[0], list) else args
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
            return left == right
        if op == "<>":
            return left != right
        if op == ">":
            return left > right
        if op == "<":
            return left < right
        if op == ">=":
            return left >= right
        return left <= right