def t_plain(S):
    s = S()
    s.set("A1", 5)
    assert s.get("A1") == 5


def t_formula_ref(S):
    s = S()
    s.set("A1", 2)
    s.set("B1", "=A1*3")
    assert s.get("B1") == 6


def t_chain_recalc(S):
    s = S()
    s.set("A1", 1)
    s.set("B1", "=A1+1")
    s.set("C1", "=B1+1")
    s.set("A1", 5)
    assert s.get("B1") == 6 and s.get("C1") == 7


def t_sum(S):
    s = S()
    for i, v in enumerate((1, 2, 3), start=1):
        s.set(f"A{i}", v)
    s.set("B1", "=SUM(A1,A2,A3)")
    assert s.get("B1") == 6


def t_avg(S):
    s = S()
    for i, v in enumerate((1, 2, 3), start=1):
        s.set(f"A{i}", v)
    s.set("B1", "=AVG(A1,A2,A3)")
    assert s.get("B1") == 2


def t_precedence(S):
    s = S()
    s.set("A1", "=2+3*4")
    assert s.get("A1") == 14


def t_parens(S):
    s = S()
    s.set("A1", "=(2+3)*4")
    assert s.get("A1") == 20


def t_div0(S):
    s = S()
    s.set("A1", "=1/0")
    assert s.get("A1") == "#DIV0!"


def t_ref_empty(S):
    s = S()
    s.set("A1", "=A9+1")
    assert s.get("A1") == 1


def t_cycle_direct(S):
    s = S()
    s.set("A1", "=A1+1")
    assert s.get("A1") == "#CYCLE!"


def t_cycle_indirect(S):
    s = S()
    s.set("A1", "=B1")
    s.set("B1", "=C1")
    s.set("C1", "=A1")
    assert s.get("A1") == "#CYCLE!" and s.get("B1") == "#CYCLE!" and s.get("C1") == "#CYCLE!"


def t_overwrite(S):
    s = S()
    s.set("A1", "=1+1")
    s.set("A1", 9)
    assert s.get("A1") == 9


def t_case_insensitive(S):
    s = S()
    s.set("a1", 4)
    s.set("B1", "=a1*2")
    assert s.get("A1") == 4 and s.get("B1") == 8


def t_negative(S):
    s = S()
    s.set("A1", "=-3+1")
    assert s.get("A1") == -2


def t_range_sum(S):
    s = S()
    for i in range(1, 6):
        s.set(f"A{i}", i)
    s.set("B1", "=SUM(A1:A5)")
    assert s.get("B1") == 15


def t_range_recalc(S):
    s = S()
    for i in range(1, 6):
        s.set(f"A{i}", i)
    s.set("B1", "=SUM(A1:A5)")
    s.set("A3", 10)
    assert s.get("B1") == 22


def t_range_twice(S):
    s = S()
    for i in range(1, 6):
        s.set(f"A{i}", i)
    s.set("B1", "=SUM(A1:A5)")
    assert s.get("B1") == 15 and s.get("B1") == 15


def t_if_true(S):
    s = S()
    s.set("A1", "=IF(2>1,10,20)")
    assert s.get("A1") == 10


def t_if_false(S):
    s = S()
    s.set("A1", "=IF(2<1,10,20)")
    assert s.get("A1") == 20


def t_if_ge(S):
    s = S()
    s.set("A1", "=IF(3>=3,1,2)")
    assert s.get("A1") == 1


def t_float_eq(S):
    s = S()
    s.set("A1", "=IF(0.1+0.2=0.3,1,2)")
    assert s.get("A1") == 1


def t_range_cycle(S):
    s = S()
    s.set("A1", "=SUM(B1:B2)")
    s.set("B1", "=A1")
    s.set("B2", 1)
    assert s.get("A1") == "#CYCLE!"


def b_mutable_default(S):
    a = S()
    b = S()
    a.set("A1", 1)
    assert b.get("A1") == 0


def b_late_binding(S):
    s = S()
    s.set("A1", 1)
    s.set("B1", "=A1+1")
    s.set("C1", "=B1+1")
    assert s.get("B1") == 2 and s.get("C1") == 3
    s.set("A1", 5)
    assert s.get("B1") == 6
    assert s.get("C1") == 7


def b_indirect_cycle(S):
    t_cycle_indirect(S)


def b_shallow_copy(S):
    s = S()
    for i in range(1, 6):
        s.set(f"A{i}", i)
    s.set("C1", "=SUM(A1:A5)+A1")
    assert s.get("C1") == 16
    s.set("A1", 2)
    assert s.get("C1") == 18


def b_float_eq(S):
    t_float_eq(S)


def b_range_stale(S):
    s = S()
    for i in range(1, 6):
        s.set(f"A{i}", i)
    s.set("B1", "=SUM(A1:A5)")
    assert s.get("B1") == 15
    s.set("A3", 10)
    assert s.get("B1") == 22


TESTS_P1 = [
    ("plain", t_plain), ("formula_ref", t_formula_ref), ("chain_recalc", t_chain_recalc),
    ("sum", t_sum), ("avg", t_avg), ("precedence", t_precedence), ("parens", t_parens),
    ("div0", t_div0), ("ref_empty", t_ref_empty), ("cycle_direct", t_cycle_direct),
    ("cycle_indirect", t_cycle_indirect), ("overwrite", t_overwrite),
    ("case_insensitive", t_case_insensitive), ("negative", t_negative),
]
TESTS_P2 = [
    ("range_sum", t_range_sum), ("range_recalc", t_range_recalc), ("range_twice", t_range_twice),
    ("if_true", t_if_true), ("if_false", t_if_false), ("if_ge", t_if_ge),
    ("float_eq", t_float_eq), ("range_cycle", t_range_cycle),
]
BUG_PROBES = [
    ("mutable_default", b_mutable_default), ("late_binding", b_late_binding),
    ("indirect_cycle", b_indirect_cycle), ("shallow_copy", b_shallow_copy),
    ("float_eq", b_float_eq), ("range_stale", b_range_stale),
]