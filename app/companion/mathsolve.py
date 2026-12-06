"""Exact math, solved by a computer algebra system (SymPy), not guessed by the language model.

Understands spoken or typed math in English, French and Darija words:
arithmetic, powers, roots, percentages, equations (linear, quadratic, polynomial, trig, exponential),
systems of equations, inequalities, derivatives, integrals (definite and indefinite), limits, sums,
simplify / factor / expand, GCD / LCM, primes and prime factors, factorials and combinations.
Word problems are first turned into equations by the language model, then solved exactly here.
A math photo can be read by the camera model first (see read_image).
"""
from __future__ import annotations

import re
import threading
from typing import Any

try:
    import sympy as sp
    from sympy.parsing.sympy_parser import (convert_xor, factorial_notation, implicit_multiplication_application,
                                            parse_expr, standard_transformations)
    AVAILABLE = True
except Exception:          # the launcher installs it; without it the simple calculator still works
    sp = None
    AVAILABLE = False

TIMEOUT_S = 8

# ------------------------------------------------------------------ words → symbols
WORDS = [
    (r"\bto the power of\b|\braised to( the power)?\b|\bpuissance\b|\bà la puissance\b|\bexposant\b", " ^ "),
    (r"\bsquared\b|\bau carr[ée]\b|\bmrabba3\b", " ^2 "), (r"\bcubed\b|\bau cube\b", " ^3 "),
    (r"\bsquare root of\b|\bracine carr[ée]e? de\b|\bracine de\b|\bjadr\b|\bجذر\b", " sqrt "),
    (r"\bcube root of\b|\bracine cubique de\b", " cbrt "),
    (r"\bmultiplied by\b|\btimes\b|\bfois\b|\bmultipli[ée] par\b|\bdarb\b|\bf\b(?=\s*\d)", " * "),
    (r"\bdivided by\b|\bover\b|\bdivis[ée] par\b|\bsur\b|\b9assam 3la\b|\bqassam 3la\b", " / "),
    (r"\bplus\b|\badded to\b|\bzayd\b|\bzid\b", " + "), (r"\bminus\b|\bmoins\b|\bna9s\b|\bne9s\b", " - "),
    (r"\bis greater than or equal to\b|\bsup[ée]rieur ou [ée]gal [àa]\b|≥", " >= "),
    (r"\bis less than or equal to\b|\binf[ée]rieur ou [ée]gal [àa]\b|≤", " <= "),
    (r"\bis greater than\b|\bgreater than\b|\bsup[ée]rieur [àa]\b", " > "),
    (r"\bis less than\b|\bless than\b|\binf[ée]rieur [àa]\b", " < "),
    (r"\bis equal to\b|\bequals?\b|\b[ée]gale?\b|\bgal\b|\bkaysawi\b|\bysawi\b", " = "),
    (r"\bpi\b|π", " pi "), (r"\binfinity\b|\binfini\b|∞", " oo "),
    (r"\bfactorial\b|\bfactorielle\b", " ! "),
    (r"\bopen(ing)? (bracket|parenthesis)\b|\bouvre la parenth[èe]se\b", " ( "),
    (r"\bclose (bracket|parenthesis)\b|\bferme la parenth[èe]se\b", " ) "),
    (r"\bnatural log(arithm)? of\b|\bln of\b|\blogarithme n[ée]p[ée]rien de\b", " ln "),
    (r"\blog(arithm)? of\b|\blogarithme de\b", " log10 "),
    (r"\bsine of\b|\bsinus de\b", " sin "), (r"\bcosine of\b|\bcosinus de\b", " cos "), (r"\btangent of\b|\btangente de\b", " tan "),
    (r"\bthe\b|\bof\b|\ble\b|\bla\b|\bde\b", " "),
]
UNICODE = {"×": "*", "÷": "/", "−": "-", "–": "-", "²": "^2", "³": "^3", "√": " sqrt ", "·": "*", "⋅": "*", "≠": "!=",
           "½": "(1/2)", "¼": "(1/4)", "¾": "(3/4)"}
FUNCS = {"sqrt", "cbrt", "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "log", "ln", "log10", "exp",
         "abs", "pi", "oo", "E", "I", "e", "factorial", "binomial", "gcd", "lcm", "floor", "ceiling", "re", "im"}

SOLVE = re.compile(r"\b(solve|r[ée]sou\w*|r[ée]soudre|find (the value of )?[a-z]\b|trouve\w* [a-z]\b|calcule [a-z]\b|7el|hall|"
                   r"what is [a-z] if|equation|[ée]quation|roots? of|racines? de|z[ée]ros? de)\b", re.I)
DERIV = re.compile(r"\b(derivative|differentiate|d[ée]riv[ée]e?|d[ée]rive\w*|dy/dx|d/dx)\b", re.I)
INTEG = re.compile(r"\b(integral|integrate|int[ée]grale?|int[ée]grer|primitive|antiderivative)\b", re.I)
LIMIT = re.compile(r"\b(limit|limite)\b", re.I)
SUM = re.compile(r"\b(sum|somme|summation)\b(?! of (the )?(digits|chiffres))", re.I)
SIMPLIFY = re.compile(r"\b(simplify|simplifie\w*)\b", re.I)
FACTOR = re.compile(r"\b(factori[sz]e|factor|factorise\w*|d[ée]compose)\b(?!ial)", re.I)
EXPAND = re.compile(r"\b(expand|d[ée]velopp\w*)\b", re.I)
GCD = re.compile(r"\b(gcd|hcf|greatest common divisor|pgcd|plus grand diviseur commun)\b", re.I)
LCM = re.compile(r"\b(lcm|least common multiple|ppcm|plus petit multiple commun)\b", re.I)
PRIME_Q = re.compile(r"\bis (\d+) (a )?prime\b|\b(\d+) (est-il|est) (un nombre )?premier\b", re.I)
PRIME_F = re.compile(r"\bprime factors? of (\d+)\b|\bfacteurs premiers de (\d+)\b|\bd[ée]compos\w* (\d+) en facteurs premiers\b", re.I)
PERCENT_OF = re.compile(r"([\d.,]+)\s*(%|percent|pour ?cent)\s*(of|de|du|des)\s*([\d.,]+)", re.I)
WHAT_PERCENT = re.compile(r"what percent(age)? (of ([\d.,]+) is ([\d.,]+)|is ([\d.,]+) of ([\d.,]+))|quel pourcentage de ([\d.,]+) (est|repr[ée]sente) ([\d.,]+)", re.I)
CHANGE_PCT = re.compile(r"\b(increase|raise|augmente\w*|decrease|reduce|lower|baisse\w*|diminue\w*)\s*([\d.,]+)\s*(by|de)\s*([\d.,]+)\s*(%|percent|pour ?cent)", re.I)
STEPS = re.compile(r"\b(step by step|steps|show (me )?(the )?(work|steps)|explain|how did you|[ée]tape|explique|montre|d[ée]taill|b tafsil)\b", re.I)
DEGREES = re.compile(r"\b(sin|cos|tan)\s*\(?\s*([\d.]+)\s*\)?\s*(degrees?|degr[ée]s?|°)", re.I)
LEAD = re.compile(r"^\s*(please\s+)?(can you\s+|could you\s+|peux-tu\s+|tu peux\s+)?(what('?s| is)|how much is|calculate|compute|evaluate|"
                  r"work out|give me|tell me|combien (font|fait|vaut)|calcule\w*|[ée]value\w*|chhal|ch7al|7seb|hseb|chno howa)\s+", re.I)


def wants_math(text: str) -> bool:
    """Is this a math question the solver should take?"""
    t = (text or "").strip()
    if not AVAILABLE or not t or len(t) > 400:
        return False
    if any(p.search(t) for p in (DERIV, INTEG, GCD, LCM, PRIME_Q, PRIME_F, PERCENT_OF, WHAT_PERCENT, CHANGE_PCT)):
        return True
    if (SOLVE.search(t) or SIMPLIFY.search(t) or FACTOR.search(t) or EXPAND.search(t) or LIMIT.search(t) or SUM.search(t)) \
            and re.search(r"\d|\b[xyzn]\b", t):
        return True
    # Anything that is only numbers, operators, functions and one-letter unknowns: "x squared minus 4 equals 0",
    # "2 to the power of 10", "sin 30 degrees", "combien font 7 fois 8", "10 factorial".
    c = _clean(t)
    if not re.search(r"\d", c) or not re.search(r"[-+*/^=<>!()]|\b(sqrt|cbrt|sin|cos|tan|ln|log10|exp)\b", c):
        return False
    words = re.findall(r"[A-Za-z_]+", c)
    return all(len(w) == 1 or w in FUNCS for w in words) and _safe(c)


def wants_steps(text: str) -> bool:
    return bool(STEPS.search(text or ""))


# ------------------------------------------------------------------ parsing
def _clean(text: str) -> str:
    t = (text or "").strip()
    for k, v in UNICODE.items():
        t = t.replace(k, v)
    t = DEGREES.sub(lambda m: f"{m.group(1)}({m.group(2)}*pi/180)", t)
    t = LEAD.sub("", t)
    t = re.sub(r"(\d),(\d{3})\b", r"\1\2", t)                  # 1,000 → 1000
    t = re.sub(r"(\d),(\d)", r"\1.\2", t)                      # 2,5 → 2.5 (French)
    for pattern, sym in WORDS:
        t = re.sub(pattern, sym, t, flags=re.I)
    t = re.sub(r"(\d)\s*x\s*(\d)", r"\1*\2", t)               # 3 x 4 → 3*4
    t = re.sub(r"\bsqrt\s+([\w.]+)", r"sqrt(\1)", t)
    t = re.sub(r"\bcbrt\s+([\w.]+)", r"cbrt(\1)", t)
    t = re.sub(r"\b(sin|cos|tan|ln|log10|exp)\s+([\w.]+)", r"\1(\2)", t)
    t = re.sub(r"\s+!", "!", t)                                # 10 factorial → 10!
    t = re.sub(r"(?<![\d)])!+\s*$|[?.]+\s*$", "", t)
    t = re.sub(r"\s+", " ", t).strip(" ,;:")
    return t


def _safe(expr: str) -> bool:
    if "__" in expr or re.search(r"[\[\]{}'\"\\;@$`]", expr):
        return False
    for name in re.findall(r"[A-Za-z_]+", expr):
        if len(name) > 1 and name not in FUNCS:
            return False
    return True


def _locals() -> dict[str, Any]:
    d = {c: sp.Symbol(c) for c in "abcdfghjkmnpqrstuvwxyz"}
    d.update({"e": sp.E, "E": sp.E, "I": sp.I, "i": sp.I, "pi": sp.pi, "oo": sp.oo, "ln": sp.log, "log": sp.log,
              "log10": lambda x: sp.log(x, 10), "sqrt": sp.sqrt, "cbrt": sp.cbrt, "abs": sp.Abs, "factorial": sp.factorial,
              "binomial": sp.binomial, "gcd": sp.gcd, "lcm": sp.lcm})
    return d


def parse(expr: str, evaluate: bool = True):
    if not _safe(expr):
        raise ValueError("I can only read numbers, letters for unknowns and math functions.")
    tr = standard_transformations + (implicit_multiplication_application, convert_xor, factorial_notation)
    return parse_expr(expr, local_dict=_locals(), transformations=tr, evaluate=evaluate)


def _relation(text: str):
    """'2x + 3 = 7' → Eq; '>' etc → relational; otherwise expression."""
    m = re.split(r"(<=|>=|!=|=|<|>)", text, maxsplit=1)
    if len(m) == 3:
        left, op, right = m
        a, b = parse(left), parse(right)
        return {"=": sp.Eq, "<": sp.Lt, ">": sp.Gt, "<=": sp.Le, ">=": sp.Ge, "!=": sp.Ne}[op](a, b, evaluate=False)
    return parse(text)


# ------------------------------------------------------------------ friendly output
def _tidy(s: str) -> str:
    """0.0500000000000000 -> 0.05 and 1.05000000000000 -> 1.05 (decimals from inputs like 1.10 euros)."""
    def one(m: re.Match) -> str:
        v = float(m.group(0))
        return str(int(v)) if v == int(v) else f"{v:.10g}"
    return re.sub(r"\d+\.\d{6,}", one, s)


def show(x) -> str:
    """Readable on screen: x² + 3x − 4, √2, π."""
    s = _tidy(sp.sstr(x) if not isinstance(x, str) else x)
    s = s.replace("**", "^").replace("sqrt", "√").replace("pi", "π").replace("oo", "∞").replace("*", "·")
    s = re.sub(r"\^2\b", "²", s)
    s = re.sub(r"\^3\b", "³", s)
    s = re.sub(r"(\d)·([a-zπ√(])", r"\1\2", s)
    s = re.sub(r"√\((\w+)\)", r"√\1", s)
    return s.replace("I", "i")


def say(x, fr: bool = False) -> str:
    """Speakable: 'x squared minus 4'."""
    s = _tidy(sp.sstr(x) if not isinstance(x, str) else x)
    rep = [(r"sqrt\(", "la racine de (" if fr else "the square root of ("), (r"\*\*2\b", " au carré" if fr else " squared"),
           (r"\*\*3\b", " au cube" if fr else " cubed"), (r"\*\*", " puissance " if fr else " to the power "),
           (r"\*", " fois " if fr else " times "), (r"/", " sur " if fr else " over "), (r"(?<=\s)-|^-", "moins " if fr else "minus "),
           (r" - ", " moins " if fr else " minus "), (r"\+", " plus "), (r"\bpi\b", "pi"), (r"\boo\b", "l'infini" if fr else "infinity"),
           (r"\bI\b", "i"), (r"\blog\(", "ln("), (r"≤", " inférieur ou égal à " if fr else " less than or equal to "),
           (r"≥", " supérieur ou égal à " if fr else " greater than or equal to "), (r"(\d)!", r"\1 factorielle" if fr else r"\1 factorial")]
    for a, b in rep:
        s = re.sub(a, b, s)
    return re.sub(r"\s+", " ", s.replace("(", " ").replace(")", " ")).strip()


def _num(x) -> str:
    try:
        v = sp.N(x, 12)
        if v.is_real is False:
            return ""
        if v.is_real:
            f = float(v)
            if abs(f - round(f)) < 1e-12:
                return str(int(round(f)))
            return f"{f:.6g}"
        return ""
    except Exception:
        return ""


def _exact_and_approx(x) -> tuple[str, str]:
    exact = show(sp.nsimplify(x) if getattr(x, "is_Float", False) else x)
    approx = _num(x)
    return exact, (approx if approx and approx != exact.replace("·", "*") and approx != exact else "")


# ------------------------------------------------------------------ the solver
def _var(expr, text: str):
    m = re.search(r"\b(?:for|with respect to|par rapport [àa]|pour|en)\s+([a-z])\b", text, re.I)
    if m:
        return sp.Symbol(m.group(1))
    free = sorted(expr.free_symbols, key=lambda s: (s.name != "x", s.name))
    return free[0] if free else sp.Symbol("x")


def _bounds(text: str) -> tuple[str, tuple[str, str] | None]:
    m = re.search(r"\b(?:from|de|between|entre)\s+(.+?)\s+(?:to|[àa]|and|et)\s+(.+?)\s*$", text, re.I)
    if m:
        return text[:m.start()], (m.group(1), m.group(2))
    return text, None


def solve(question: str) -> dict[str, Any]:
    """Solve and return {'ok', 'kind', 'problem', 'answer' (screen), 'speech', 'steps': [...]}."""
    fr = bool(re.search(r"[éèàç]|\b(r[ée]sou\w*|calcule\w*|combien|d[ée]riv[ée]e|int[ée]grale|racine|fois|moins|[ée]gale?|quel\w*|font)\b", question, re.I))
    out: dict[str, Any] = {"ok": False}

    def work() -> None:
        try:
            out.update(_solve(question, fr))
        except Exception as exc:
            out.update(ok=False, error=str(exc)[:200])

    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(TIMEOUT_S)
    if th.is_alive():
        return {"ok": False, "error": "This one takes too long to solve exactly."}
    out["fr"] = fr
    return out


def _solve(q: str, fr: bool) -> dict[str, Any]:
    t = re.sub(r"\s+", " ", STEPS.sub(" ", q)).strip(" ,.")      # "… step by step" is a wish, not math
    # ---- percentages
    if m := PERCENT_OF.search(t):
        p, n = float(m.group(1).replace(",", ".")), float(m.group(4).replace(",", "."))
        r = sp.Rational(str(p)) * sp.Rational(str(n)) / 100
        return _result("percent", f"{show(p)}% × {show(n)}", r, fr)
    if m := WHAT_PERCENT.search(t):
        g = [x for x in m.groups() if x and re.match(r"[\d.,]+$", x)]
        if m.group(2) and m.group(2).startswith("of"):
            whole, part = g[0], g[1]
        elif m.group(7):
            whole, part = g[0], g[1]
        else:
            part, whole = g[0], g[1]
        r = sp.Rational(part.replace(",", ".")) / sp.Rational(whole.replace(",", ".")) * 100
        res = _result("percent", f"{part} / {whole} × 100", r, fr)
        res["answer"] += " %"
        res["speech"] = res["speech"].rstrip(".") + (" pour cent." if fr else " percent.")
        return res
    if m := CHANGE_PCT.search(t):
        n, p = sp.Rational(m.group(2).replace(",", ".")), sp.Rational(m.group(4).replace(",", "."))
        down = re.match(r"(decrease|reduce|lower|baisse|diminue)", m.group(1), re.I)
        r = n * (1 - p / 100) if down else n * (1 + p / 100)
        return _result("percent", f"{n} {'−' if down else '+'} {p}%", r, fr)
    # ---- number theory
    if m := PRIME_Q.search(t):
        n = int(m.group(1) or m.group(3))
        ok = sp.isprime(n)
        if fr:
            speech = f"Oui, {n} est un nombre premier." if ok else f"Non, {n} n'est pas premier : {n} = {say(_factor_str(n), fr)}."
        else:
            speech = f"Yes, {n} is prime." if ok else f"No, {n} is not prime: {n} = {_factor_str(n).replace('*', ' times ')}."
        return {"ok": True, "kind": "prime", "problem": f"{n}", "answer": ("prime" if ok else show(_factor_str(n))), "speech": speech, "steps": []}
    if m := PRIME_F.search(t):
        n = int(next(g for g in m.groups() if g))
        f = _factor_str(n)
        return {"ok": True, "kind": "factors", "problem": str(n), "answer": show(f),
                "speech": (f"{n} = {f.replace('*', ' fois ').replace('**', ' puissance ')}." if fr else f"{n} = {say(f)}."), "steps": []}
    if GCD.search(t) or LCM.search(t):
        nums = [int(x) for x in re.findall(r"\d+", t)]
        if len(nums) >= 2:
            fn, name = (sp.gcd, "PGCD" if fr else "GCD") if GCD.search(t) else (sp.lcm, "PPCM" if fr else "LCM")
            r = nums[0]
            for x in nums[1:]:
                r = fn(r, x)
            return _result(name, f"{name}({', '.join(map(str, nums))})", r, fr)
    # ---- calculus
    body = re.sub(r"^.*?\b(derivative|differentiate|d[ée]riv[ée]e?|d[ée]rive\w*|integral|integrate|int[ée]grale?|int[ée]grer|"
                  r"primitive|antiderivative|limit|limite|sum|somme|summation|simplify|simplifie\w*|factori[sz]e|factor|"
                  r"factorise\w*|expand|d[ée]velopp\w*|solve|r[ée]sou\w*|r[ée]soudre)\b\s*(of|de|du|la|for|pour)?\s*", "", t, flags=re.I)
    if DERIV.search(t):
        text = re.sub(r"\s*\b(with respect to|par rapport [àa])\s+[a-z]\b", "", body, flags=re.I)
        order = 2 if re.search(r"\bsecond\b|\bseconde\b", t, re.I) else 1
        e = parse(_clean(text))
        v = _var(e, t)
        r = sp.expand(sp.simplify(sp.diff(e, v, order)))
        res = _result("derivative", f"d{'²' if order == 2 else ''}/d{v}{'²' if order == 2 else ''} ({show(e)})", r, fr)
        return res
    if INTEG.search(t):
        text, bounds = _bounds(body)
        text = re.sub(r"\s*\b(d[a-z]|with respect to [a-z]|par rapport [àa] [a-z])\s*$", "", text.strip(), flags=re.I)
        e = parse(_clean(text))
        v = _var(e, t)
        if bounds:
            a, b = parse(_clean(bounds[0])), parse(_clean(bounds[1]))
            r = sp.integrate(e, (v, a, b))
            return _result("integral", f"∫ from {show(a)} to {show(b)} of {show(e)} d{v}", r, fr)
        r = sp.integrate(e, v)
        res = _result("integral", f"∫ {show(e)} d{v}", r, fr)
        res["answer"] += " + C"
        res["speech"] = res["speech"].rstrip(".") + (" plus une constante." if fr else " plus a constant.")
        return res
    if LIMIT.search(t):
        m = re.search(r"(.+?)\s*\b(as|when|quand|lorsque)\s+([a-z])\s*(goes to|approaches|tends to|tend vers|->|→)\s*(.+)$", body, re.I)
        if not m:
            raise ValueError("Say it like: limit of sin x over x as x goes to 0.")
        e = parse(_clean(m.group(1)))
        v, a = sp.Symbol(m.group(3)), parse(_clean(m.group(5)))
        r = sp.limit(e, v, a)
        return _result("limit", f"lim {v}→{show(a)} {show(e)}", r, fr)
    if SUM.search(t) and re.search(r"\b(from|de|for|pour)\b", t, re.I):
        m = re.search(r"(.+?)\s*\b(?:for|pour)?\s*([a-z])\s*(?:from|de|=)\s*(.+?)\s*(?:to|[àa])\s*(.+)$", body, re.I)
        if m:
            e = parse(_clean(m.group(1)))
            v = sp.Symbol(m.group(2))
            r = sp.summation(e, (v, parse(_clean(m.group(3))), parse(_clean(m.group(4)))))
            return _result("sum", f"Σ {show(e)}, {v} = {m.group(3)} … {m.group(4)}", r, fr)
    if SIMPLIFY.search(t) or FACTOR.search(t) or EXPAND.search(t):
        e = parse(_clean(body))
        if FACTOR.search(t) and e.is_Integer:
            f = _factor_str(int(e))
            return {"ok": True, "kind": "factors", "problem": str(e), "answer": show(f), "speech": f"{e} = {say(f, fr)}.", "steps": []}
        if FACTOR.search(t):
            r, kind = sp.factor(e), "factor"
        elif EXPAND.search(t):
            r, kind = sp.expand(e), "expand"
        else:
            r, kind = sp.simplify(e), "simplify"
        return _result(kind, show(e), r, fr)
    # ---- equations, systems, inequalities
    text = _clean(body if SOLVE.search(t) else t)
    parts = [p for p in re.split(r"\s*(?:;|,|\band\b|\bet\b)\s*", text) if re.search(r"[=<>]", p)]
    if len(parts) >= 2:
        eqs = [_relation(p) for p in parts]
        syms = sorted(set().union(*[e.free_symbols for e in eqs]), key=lambda s: s.name)
        sol = sp.solve(eqs, syms, dict=True)
        if not sol:
            return {"ok": True, "kind": "system", "problem": "; ".join(show(e) for e in eqs), "answer": "no solution",
                    "speech": "Ce système n'a pas de solution." if fr else "This system has no solution.", "steps": []}
        s0 = sol[0]
        ans = ", ".join(f"{k} = {show(v)}" for k, v in s0.items())
        speech = ", ".join(f"{k} {'vaut' if fr else 'equals'} {say(v, fr)}" for k, v in s0.items())
        return {"ok": True, "kind": "system", "problem": "; ".join(show(e) for e in eqs), "answer": ans, "speech": speech + ".", "steps": []}
    if re.search(r"[=<>]", text):
        rel = _relation(text)
        v = _var(rel, t)
        if isinstance(rel, sp.Equality):
            expr = sp.simplify(rel.lhs - rel.rhs)
            if not expr.free_symbols:
                truth = bool(sp.simplify(expr) == 0)
                return {"ok": True, "kind": "check", "problem": show(rel), "answer": "true" if truth else "false",
                        "speech": ("C'est vrai." if truth else "C'est faux.") if fr else ("That's true." if truth else "That's false."), "steps": []}
            sols = sp.solve(rel, v)
            steps = _steps_for(expr, v, fr)
            if not sols:
                return {"ok": True, "kind": "equation", "problem": show(rel), "answer": "no solution",
                        "speech": "Pas de solution." if fr else "There is no solution.", "steps": steps}
            reals = [s for s in sols if s.is_real is not False]
            use = reals or sols
            ans = " or ".join(f"{v} = {show(s)}" + (f" ≈ {_num(s)}" if _num(s) and _num(s) != show(s) else "") for s in use[:6])
            join = " ou " if fr else " or "
            speech = join.join(f"{v} {'vaut' if fr else 'equals'} {say(s, fr)}" + (f", {'environ' if fr else 'about'} {_num(s)}"
                                                                                 if _num(s) and _num(s) != sp.sstr(s) else "") for s in use[:4])
            if not reals:
                speech += " (solutions complexes)" if fr else " (complex solutions)"
            return {"ok": True, "kind": "equation", "problem": show(rel), "answer": ans.replace(" or ", " ou ") if fr else ans,
                    "speech": speech + ".", "steps": steps}
        sol = sp.solveset(rel, v, sp.S.Reals)
        text_sol = _intervals(sol, v, fr)
        return {"ok": True, "kind": "inequality", "problem": show(rel), "answer": text_sol,
                "speech": re.sub(r"\s+", " ", (f"La solution est {say(text_sol, fr)}." if fr else f"The solution is {say(text_sol)}.")
                .replace("<", " less than " if not fr else " inférieur à ").replace(">", " greater than " if not fr else " supérieur à ")),
                "steps": []}
    # ---- plain expression
    e = parse(text)
    if e.free_symbols:
        r = sp.simplify(e)
        return _result("simplify", show(e), r, fr)
    try:
        shown = show(parse(text, evaluate=False))
    except Exception:
        shown = text
    return _result("calc", shown, e, fr)


def _intervals(sol, v, fr: bool) -> str:
    """Union(Interval(-oo, -2), Interval(2, oo)) → 'x < −2 or x > 2'."""
    parts = sol.args if isinstance(sol, sp.Union) else [sol]
    out = []
    for iv in parts:
        if isinstance(iv, sp.Interval):
            lo = "" if iv.start == -sp.oo else f"{show(iv.start)} {'<' if iv.left_open else '≤'} "
            hi = "" if iv.end == sp.oo else f" {'<' if iv.right_open else '≤'} {show(iv.end)}"
            if not lo and not hi:
                out.append("toujours vrai" if fr else "all real numbers")
            elif not lo:
                out.append(f"{v}{hi}")
            elif not hi:
                out.append(f"{v} {'>' if iv.left_open else '≥'} {show(iv.start)}")
            else:
                out.append(f"{lo}{v}{hi}")
        elif sol == sp.S.EmptySet:
            out.append("aucune solution" if fr else "no solution")
        else:
            out.append(show(iv))
    return (" ou " if fr else " or ").join(out)


def _factor_str(n: int) -> str:
    return "*".join(f"{p}**{k}" if k > 1 else str(p) for p, k in sorted(sp.factorint(n).items()))


def _result(kind: str, problem: str, r, fr: bool) -> dict[str, Any]:
    exact, approx = _exact_and_approx(r)
    if kind == "calc":
        shown = problem.replace("·", " × ")
        answer = (f"{shown} = {exact}" if shown != exact else exact) + (f" ≈ {approx}" if approx else "")
        return {"ok": True, "kind": kind, "problem": problem, "answer": answer,
                "speech": (f"Ça fait {say(r, fr)}" if fr else f"That's {say(r)}") + (f", {'environ' if fr else 'about'} {approx}" if approx else "") + ".",
                "steps": []}
    if fr:
        speech = f"Ça fait {say(r, fr)}" + (f", environ {approx}" if approx else "") + "."
    else:
        speech = f"It's {say(r)}" + (f", about {approx}" if approx else "") + "."
    return {"ok": True, "kind": kind, "problem": problem, "answer": exact + (f" ≈ {approx}" if approx else ""),
            "speech": speech, "steps": []}


def _steps_for(expr, v, fr: bool) -> list[str]:
    """Clear steps for linear and quadratic equations (the most common at school)."""
    try:
        poly = sp.Poly(expr, v)
    except Exception:
        return []
    if poly.degree() == 1:
        a, b = poly.all_coeffs()
        return [f"{show(a)}{v} + ({show(b)}) = 0",
                (f"{show(a)}{v} = {show(-b)}"),
                f"{v} = {show(-b)} / {show(a)} = {show(sp.nsimplify(-b / a))}"]
    if poly.degree() == 2:
        a, b, c = poly.all_coeffs()
        d = sp.simplify(b ** 2 - 4 * a * c)
        p = lambda z: f"({show(z)})" if z.is_negative else show(z)  # noqa: E731
        steps = [f"a = {show(a)}, b = {show(b)}, c = {show(c)}",
                 f"Δ = b² − 4ac = {p(b)}² − 4·{p(a)}·{p(c)} = {show(d)}"]
        if d.is_positive:
            steps.append(f"Δ > 0: {'deux solutions' if fr else 'two solutions'}, {v} = (−b ± √Δ) / 2a")
        elif d.is_zero:
            steps.append(f"Δ = 0: {'une solution double' if fr else 'one double solution'}, {v} = −b / 2a")
        elif d.is_negative:
            steps.append(f"Δ < 0: {'pas de solution réelle' if fr else 'no real solution'}")
        return steps
    return []


# ------------------------------------------------------------------ word problems and photos
TRANSLATE_PROMPT = (
    "Turn the user's math problem into input for a computer algebra system. Reply with ONE line only, no words:\n"
    "either   SOLVE: <equation>; <equation> FOR: <variables>\n"
    "or       EVAL: <expression>\n"
    "Use * for multiply, ^ for powers, sqrt(), pi. Example: 'I'm 3 times as old as my son, together we are 48' → "
    "SOLVE: a = 3*s; a + s = 48 FOR: a, s")


def from_words(question: str) -> dict[str, Any] | None:
    """A word problem: the language model writes the equations, SymPy solves them exactly."""
    from . import cloud, llm
    try:
        if cloud.ready():
            line = "".join(p for p in cloud.stream([{"role": "system", "content": TRANSLATE_PROMPT},
                                                    {"role": "user", "content": question}], max_tokens=500, temperature=0)
                           if isinstance(p, str))
        else:
            line = llm.complete(question, TRANSLATE_PROMPT, num_predict=80, temperature=0.1, timeout=30)
    except Exception as exc:
        print(f"[math] word problem: {exc}", flush=True)
        return None
    line = next((l.strip() for l in line.splitlines() if re.match(r"\s*(SOLVE|EVAL)\s*:", l, re.I)), "")
    if m := re.match(r"\s*EVAL\s*:\s*(.+)$", line, re.I):
        res = solve(m.group(1))
    elif m := re.match(r"\s*SOLVE\s*:\s*(.+?)(?:\s+FOR\s*:\s*(.+))?$", line, re.I):
        res = solve(m.group(1))
    else:
        return None
    if res.get("ok"):
        res["model_wrote"] = line
    return res if res.get("ok") else None


READ_PROMPT = ("Copy the math written in this image exactly, as one line of plain text using * / ^ sqrt() and =. "
               "If there are several equations, separate them with ;. Write nothing else.")


def read_image(image_b64: str) -> str:
    """Read a written equation through the camera (cloud vision if available, otherwise the Mac's vision model)."""
    from . import cloud, llm
    from .settings import config
    msgs = [{"role": "user", "content": READ_PROMPT, "images": [image_b64]}]
    if cloud.vision_ready():
        try:
            return "".join(p for p in cloud.stream(msgs, max_tokens=300, temperature=0, model=cloud.vision_model())
                           if isinstance(p, str)).strip()
        except Exception as exc:
            print(f"[math] cloud vision: {exc}", flush=True)
    for _ in llm.wake_local():
        pass
    model = llm.resolve(config()["vision_model"])
    return "".join(p for p in llm.stream_chat(msgs, model, 120, 0.1) if isinstance(p, str)).strip()


def answer_text(res: dict[str, Any], steps: bool) -> str:
    """What Marvis says."""
    fr = res.get("fr")
    text = res["speech"]
    if steps and res.get("steps"):
        text = (" ".join(s.rstrip(".") + "." for s in res["steps"])) + " " + text
    return text
