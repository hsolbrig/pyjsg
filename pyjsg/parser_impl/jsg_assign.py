"""
Which properties of an object go with which members of its definition, and which definitions can't be satisfied.

This does the same as assign.js and lint.js in https://github.com/ericprud/jsg
"""
import warnings
from collections.abc import Callable, Iterable
from typing import Any

from pyjsg.parser.jsgParser import jsgParser
from pyjsg.parser_impl.jsg_schema import JSGSchema, card_of, literal_text

# Give up after this many partial assignments. Only names that several members can take add to them.
LIMIT = 100000


class JSGWarning(UserWarning):
    """ Something in a grammar that can't be satisfied, or can't have the effect that it suggests """


class _GiveUp(Exception):
    pass


class Names:
    """ The property names that expressions mention, which wildcards don't apply to """
    def __init__(self, schema: JSGSchema) -> None:
        self._schema = schema
        self._cache: dict[int, set[str]] = {}       # by id, as expressions are dictionaries that the schema holds

    def rule(self, name: str) -> Any:
        """ What a rule stands for, or None if name isn't a rule """
        definition = self._schema.definitions.get(name)
        return definition['expr'] if definition and definition['type'] == 'rule' else None

    def __call__(self, expr: Any) -> set[str]:
        if id(expr) not in self._cache:
            self._cache[id(expr)] = self._add(expr, set(), set())
        return self._cache[id(expr)]

    def _add(self, expr: Any, names: set[str], visited: set[str]) -> set[str]:
        if isinstance(expr, dict):
            if expr['type'] == 'property':
                names.update(expr['names'])
            elif expr['type'] in ('list', 'or'):
                for e in expr['exprs']:
                    self._add(e, names, visited)
            elif expr['type'] == 'reference' and expr['id'] not in visited:
                visited.add(expr['id'])
                self._add(self.rule(expr['id']), names, visited)
        return names


def assignable(names: Names, expr: Any, keys: list[str], known: Iterable[str],
               accepts: Callable[[str, Any], bool] | None = None,
               matches: Callable[[str, str], bool] | None = None) -> bool | None:
    """
    Try every way to assign keys to the members of expr. A name pattern doesn't have a choice: it takes all the keys
    that it matches, unless expr mentions them or an earlier pattern took them.

    :param names: names in the schema that expr comes from
    :param expr: definition of the object
    :param keys: names of the object's properties
    :param known: keys that are already accounted for
    :param accepts: whether a key's value matches a type
    :param matches: whether a key matches the terminal in a name pattern
    :return: whether all the keys can be assigned, or None after giving up. Without accepts, it is instead whether the
    members can get the keys that they need, if any keys are left over and any value will do.
    """
    # Sets of keys are bit masks. A state is the set that has been assigned so far.
    bits = {key: 1 << i for i, key in enumerate(keys)}
    mentioned = names(expr)
    verdicts: dict[tuple[str, int], bool] = {}
    work = 0

    def mask_of(some: Iterable[str]) -> int:
        return sum(bits.get(name, 0) for name in set(some))

    def ok(key: str, to: Any) -> bool:
        if accepts is None:
            return True
        if (key, id(to)) not in verdicts:
            verdicts[key, id(to)] = accepts(key, to)
        return verdicts[key, id(to)]

    def repeat(e: dict, states: set[int], elsewhere: int, once: Callable[[int, int], Iterable[int]]) -> set[int]:
        """ Apply e as often as its cardinality allows. elsewhere has the keys that other members could take. """
        nonlocal work
        low, high = e['card']
        if accepts is None:
            # There's no need to take more than e has to, or than a repetition of what contains it has to
            high = max(low, 1 if high is None else min(high, 1))
        could = mask_of(names(e))
        must = could & ~elsewhere if accepts else 0         # No other member can take these
        results = set(states) if low == 0 else set()
        n = 0
        while states and (high is None or n < high):
            n += 1
            following = set()
            for state in states:
                first = must & ~state
                first &= -first                             # Order doesn't matter, so take these from first to last
                for s in once(state, elsewhere if high == 1 else elsewhere | could):
                    # Repeating something that takes nothing gets nowhere
                    if (s != state or e['card'] == (1, 1)) and s & first == first:
                        following.add(s)
            states = following
            work += len(states)
            if work > LIMIT:
                raise _GiveUp
            if n >= low:
                results |= states
        return {s for s in results if must & ~s == 0}

    def walk(e: Any, states: set[int], elsewhere: int) -> set[int]:
        kind = e['type'] if isinstance(e, dict) else None
        if kind == 'property':
            return repeat(e, states, elsewhere, lambda state, _: [
                state | bits[name] for name in e['names']
                if name in bits and not state & bits[name] and ok(name, e['to'])])
        if kind == 'reference' and names.rule(e['id']) is not None:
            return repeat(e, states, elsewhere, lambda state, others: walk(names.rule(e['id']), {state}, others))
        if kind == 'list':
            for i, member in enumerate(e['exprs']):
                others = elsewhere
                for j, other in enumerate(e['exprs']):
                    if i != j:
                        others |= mask_of(names(other))
                states = walk(member, states, others)
            return states
        if kind == 'or':
            return set().union(*(walk(alternative, states, elsewhere) for alternative in e['exprs']))
        if kind == 'match' and accepts:
            low, high = e['card']
            results = set()
            for state in states:
                found = [k for k in keys if not state & bits[k] and k not in mentioned and matches(k, e['from'])]
                if len(found) >= low and (high is None or len(found) <= high) and all(ok(k, e['to']) for k in found):
                    results.add(state | mask_of(found))
            return results
        return states

    try:
        final = walk(expr, {mask_of(known)}, 0)
    except _GiveUp:
        return None
    return (1 << len(keys)) - 1 in final if accepts else bool(final)


# --------------------------------------------------------------------------------------------------------- lint

def _card_text(card: tuple[int, int | None]) -> str:
    low, high = card
    if high is None:
        return '*' if low == 0 else '+' if low == 1 else f'{{{low},}}'
    return f'{{{low}}}' if low == high else f'{{{low},{high}}}'


def _words(schema: JSGSchema, name: str) -> list[str] | None:
    """ The strings that a terminal matches, or None if they're not just a few quoted strings """
    def alternatives(ctx: jsgParser.LexerAltListContext) -> list[str] | None:
        every = [sequence(alt.lexerElements().lexerElement() if alt.lexerElements() else []) for alt in ctx.lexerAlt()]
        return None if None in every else [word for words in every for word in words]

    def sequence(elements: list[jsgParser.LexerElementContext]) -> list[str] | None:
        rval = ['']
        for ctx in elements:
            words = element(ctx)
            if words is None or len(rval) * len(words) > 1000:
                return None
            rval = [a + b for a in rval for b in words]
        return rval

    def element(ctx: jsgParser.LexerElementContext) -> list[str] | None:
        if ctx.ebnfSuffix() and card_of(ctx.ebnfSuffix()) != (0, 1):
            return None
        atom = ctx.lexerAtom()
        if not atom:
            words = alternatives(ctx.lexerBlock().lexerAltList())
        elif atom.ANY() or atom.LEXER_CHAR_SET():
            words = None
        elif atom.lexerTerminal().STRING():
            words = [literal_text(atom.getText())]
        else:
            words = _words(schema, atom.getText())
        return words if words is None or not ctx.ebnfSuffix() else [''] + words

    rule = schema.terminal_rules.get(name)
    return None if rule is None or rule.jsonType() else alternatives(rule.lexerAltList())


def lint(schema: JSGSchema) -> list[str]:
    """ Find definitions that nothing can satisfy, and cardinalities that can't have the effect that they suggest, and
    definitions and directives that others hide """
    names = Names(schema)
    problems = list(schema.problems)

    def patterns_in(e: Any, visited: set[str]) -> list[dict]:
        if not isinstance(e, dict):
            return []
        if e['type'] == 'match':
            return [e]
        if e['type'] in ('list', 'or'):
            return [p for x in e['exprs'] for p in patterns_in(x, visited)]
        if e['type'] == 'reference' and e['id'] not in visited:
            visited.add(e['id'])
            return patterns_in(names.rule(e['id']), visited)
        return []

    def lint_object(expr: Any, where: str) -> None:
        mentioned = names(expr)
        if assignable(names, expr, sorted(mentioned), []) is False:
            problems.append(f"{where}: can't be satisfied: it needs more properties than it has different names for")
        for e in patterns_in(expr, set()):
            words = _words(schema, e['from'])
            if words is None:
                continue
            free = len(set(words) - mentioned)
            if free < e['card'][0]:
                problems.append(f"{where}: {e['from']}-> can't be satisfied: it needs {e['card'][0]} properties, but matches "
                                f"{free} name{'' if free == 1 else 's'} that the object doesn't mention")

    def visit(e: Any, where: str) -> None:
        if isinstance(e, list):
            for x in e:
                visit(x, where)
        elif isinstance(e, dict):
            if e.get('type') == 'object':
                lint_object(e['expr'], where)
            if e.get('type') == 'property' and len(e['names']) == 1 and (e['card'][1] is None or e['card'][1] > 1):
                name, card = e['names'][0], _card_text(e['card'])
                problems.append(f"{where}: {name} has cardinality {card}, but an object can't repeat a property. For an array, "
                                f"use {name}:[...{card}]")
            for x in e.values():
                visit(x, where)

    for name, definition in schema.definitions.items():
        if definition['type'] != 'terminal':
            visit(definition, name)
    return problems


def report(schema: JSGSchema, how: str = 'warn') -> None:
    """ Tell the user what lint finds.  how: "warn", raise a ValueError ("error"), or "ignore" it """
    if how not in ('warn', 'error', 'ignore'):
        raise ValueError(f"unexpected value for lint: {how}")
    problems = lint(schema) if how != 'ignore' else []
    if problems and how == 'error':
        raise ValueError('\n'.join(problems))
    for problem in problems:
        warnings.warn(problem, JSGWarning, stacklevel=3)
