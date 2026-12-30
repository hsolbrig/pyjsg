"""
Validate JSON against a JSG grammar.

    python -m pyjsg.validator [-l] [-v] [-e] schema.jsg data.json ...

This interprets the grammar, and covers all of JSG. pyjsg.validate_json instead generates Python classes from it and
loads the JSON into them, which some constructs have no equivalent for.
"""
import json
import sys
from argparse import ArgumentParser
from typing import Any

from pyjsg.jsglib.jsg_strings import as_double, is_integer, is_number, text_of
from pyjsg.parser_impl.jsg_assign import Names, assignable, lint, report
from pyjsg.parser_impl.jsg_load import load as load_url, Loader
from pyjsg.parser_impl.jsg_schema import JSGSchema, ONE

LITERALS = {'true': True, 'false': False, 'null': None}


def kinds_of(value: Any) -> tuple[str, ...]:
    """ The names in @string etc. that apply to a value: 1 is both @number and @int """
    if value is None:
        return 'null',
    if isinstance(value, bool):
        return 'bool',
    if isinstance(value, (int, float)):
        return ('number', 'int') if is_integer(value) else ('number' if is_number(value) else 'number out of range', )
    return {str: 'string', list: 'array', dict: 'object'}[type(value)],


def same(a: Any, b: Any) -> bool:
    """ Equality of JSON values: unlike in Python, true is not 1 """
    if kinds_of(a) != kinds_of(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(v, b[k]) for k, v in a.items())
    return as_double(a) == as_double(b) if kinds_of(a)[0].startswith('number') else a == b


def show(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 200 else text[:200] + '…'


def within(n: int | float, card: tuple[int, int | None]) -> bool:
    return n >= card[0] and (card[1] is None or n <= card[1])


def describe(t: Any) -> str:
    """ A type in something like JSG, for error messages """
    if isinstance(t, str):
        return t
    kind = t['type']
    if kind == 'reference':
        return t['id']
    if kind == 'constant':
        return json.dumps(t['value'])
    if kind == 'kind':
        return '@' + t['kind']
    if kind == 'range':
        return f"{t['card'][0]}..{'' if t['card'][1] is None else t['card'][1]}"
    if kind == 'or':
        return '(' + ' | '.join(describe(e) for e in t['exprs']) + ')'
    if kind == 'except':
        return f"{describe(t['base'])} - {describe(t['not'])}"
    if kind == 'valueOf':
        return '$' + t['id']
    if kind == 'list':
        return ' '.join(describe(e) for e in t['exprs'])
    if kind == 'property':
        return f"{'|'.join(t['names'])}:{describe(t['to'])}"
    if kind == 'match':
        return f"{t['from']}->{describe(t['to'])}"
    if kind == 'object':
        return '{' + describe(t['expr']) + '}'
    return {'epsilon': '', 'array': '[…]', 'map': '{…}'}[kind]


class JSGValidator:
    """ Checks JSON values, as loaded by the json module, against a grammar """

    def __init__(self, jsg: str | JSGSchema, url: str | None = None, load: Loader | None = load_url,
                 lint: str = 'warn') -> None:
        """
        :param jsg: grammar
        :param url: URL or path of the grammar, which .IMPORTs are relative to.  Default: the current directory
        :param load: reads imported grammars
        :param lint: what to do about definitions that can't be satisfied: issue a JSGWarning ("warn"), raise a
        ValueError ("error") or "ignore" them
        """
        self.schema = jsg if isinstance(jsg, JSGSchema) else JSGSchema(jsg, url, load)
        report(self.schema, lint)
        self._names = Names(self.schema)
        # Whether objects match definitions, so that alternatives and assignments don't have to find out again
        self._verdicts: dict[tuple[int, int], bool] = {}
        # How many calls to assignable() are in progress.  They need verdicts, not messages.
        self._trying = 0
        # The objects that are being validated, innermost last, with the property names that their definitions mention
        self._scopes: list[tuple[dict, set[str]]] = []

    @classmethod
    def from_file(cls, location: str, lint: str = 'warn') -> "JSGValidator":
        """ Load a grammar from a path or a file:, http: or https: URL """
        return cls(JSGSchema.from_file(location), lint=lint)

    def validate(self, value: Any) -> list[str]:
        """ Return a list of errors, which is empty if value conforms to the first definition in the grammar """
        if self.schema.start is None:
            raise ValueError("The grammar has no definitions")
        self._scopes = []
        self._verdicts = {}
        return self._named(value, self.schema.start, [])

    # ---------------------------------------------------------------------------------------------------- types
    # `known` collects the names of the properties of the current object that have been accounted for.

    def _named(self, value: Any, name: str, known: list[str]) -> list[str]:
        if name == '.':
            return []
        definition = self.schema.definitions.get(name)
        if definition is None:
            if name in LITERALS:
                return [] if same(value, LITERALS[name]) else [f"Expected {show(value)} to be {name}"]
            raise ValueError(f"no definition for {name}")
        if definition['type'] == 'object':
            return self._object(value, definition, name)
        if definition['type'] == 'rule':
            return self._expr(value, definition['expr'], known)
        if definition['type'] == 'terminal':
            return self._terminal(value, definition, name)
        return self._expr(value, definition, known)

    @staticmethod
    def _terminal(value: Any, terminal: dict, name: str) -> list[str]:
        kinds = kinds_of(value)
        if terminal['kind'] and terminal['kind'] not in kinds:
            return [f"Expected {show(value)} to be of JSON type {terminal['kind']}"]
        if terminal['regexp'] is None:
            return []
        if kinds[0] not in ('string', 'number', 'bool'):
            return [f"Expected {show(value)} to be of JSON type string"]
        return [] if terminal['regexp'].fullmatch(text_of(value)) else [f"Expected {show(value)} to match {name}"]

    def _expr(self, value: Any, expr: Any, known: list[str]) -> list[str]:
        """ Test a value against a type, or an object against a set of properties """
        if isinstance(expr, str):
            return self._named(value, expr, known)
        return getattr(self, '_expr_' + expr['type'])(value, expr, known)

    def _expr_constant(self, value: Any, expr: dict, _) -> list[str]:
        return [] if same(value, expr['value']) else [f"Expected {show(value)} to be {show(expr['value'])}"]

    def _expr_kind(self, value: Any, expr: dict, _) -> list[str]:
        return [] if expr['kind'] in kinds_of(value) else [f"Expected {show(value)} to be of JSON type {expr['kind']}"]

    def _expr_range(self, value: Any, expr: dict, _) -> list[str]:
        return [] if 'int' in kinds_of(value) and within(as_double(value), expr['card']) else \
            [f"Expected {show(value)} to be in {describe(expr)}"]

    def _expr_except(self, value: Any, expr: dict, known: list[str]) -> list[str]:
        errors = self._expr(value, expr['base'], known)
        if not errors and not self._expr(value, expr['not'], known[:]):
            errors = [f"Expected {show(value)} to match {describe(expr)}"]
        return errors

    def _expr_valueOf(self, value: Any, expr: dict, _) -> list[str]:
        if not self._scopes:
            raise ValueError(f"{describe(expr)} is not inside an object")
        obj = self._scopes[-1][0]
        if expr['id'] not in obj:
            return [f"Expected \"{expr['id']}\" in {show(obj)}"]
        other = obj[expr['id']]
        return [] if same(value, other) else [f"Expected {show(value)} to equal {describe(expr)}, which is {show(other)}"]

    def _expr_object(self, value: Any, expr: dict, _) -> list[str]:
        return self._object(value, expr, None)

    def _expr_map(self, value: Any, expr: dict, known: list[str]) -> list[str]:
        if not isinstance(value, dict):
            return [f"Expected {show(value)} to be of JSON type object"]
        errors = []
        for key, member in value.items():
            errors += self._named(key, expr['from'], known) + self._within(key, self._expr(member, expr['to'], known))
        return errors

    def _expr_array(self, value: Any, expr: dict, known: list[str]) -> list[str]:
        if not isinstance(value, list):
            return [f"Expected {show(value)} to be an array"]
        if 'seq' in expr:
            errors = self._sequence(value, expr['seq'], known)
        else:
            errors = [] if within(len(value), expr['card']) else \
                [f"Expected {self._count(expr['card'])} array members, saw {len(value)}"]
            for i, member in enumerate(value):
                errors += self._within(i, self._expr(member, expr['of'], known))
        for part in expr['includes']:
            n = sum(1 for member in value if not self._expr(member, part['of'], known[:]))
            if not within(n, part['card']):
                errors.append(f"Expected {self._count(part['card'])} array members to match {describe(part['of'])}, saw {n}")
        return errors

    def _sequence(self, value: list, parts: list[dict], known: list[str]) -> list[str]:
        """ Each part takes as many members as it can, and gives some back if the rest then fails """
        furthest = (-1, [])

        def fail(at: int, errors: list[str]) -> bool:
            nonlocal furthest
            if at > furthest[0]:
                furthest = at, errors
            return False

        def match(part: int, at: int) -> bool:
            if part == len(parts):
                return at == len(value) or fail(at, [f"Unexpected array member {at}: {show(value[at])}"])
            low, high = parts[part]['card']
            n = 0
            while (high is None or n < high) and at + n < len(value):
                errors = self._expr(value[at + n], parts[part]['of'], known[:])
                if errors:
                    fail(at + n, self._within(at + n, errors))
                    break
                n += 1
            if n < low:
                fail(at + n, [f"Expected array member {at + n} to match {describe(parts[part]['of'])}"])
            return any(match(part + 1, at + taken) for taken in range(n, low - 1, -1))

        return [] if match(0, 0) else furthest[1]

    @staticmethod
    def _count(card: tuple[int, int | None]) -> str:
        low, high = card
        return f"at least {low}" if high is None else str(low) if low == high else f"{low} to {high}"

    @staticmethod
    def _within(where: str | int, errors: list[str]) -> list[str]:
        return [f"{where}: {e}" for e in errors]

    # --------------------------------------------------------------------------------------------------- objects

    def _object(self, obj: Any, definition: dict, name: str | None) -> list[str]:
        """ name is None for an object that is defined inline, which .TYPE can't apply to """
        if not isinstance(obj, dict):
            return [f"Expected {show(obj)} to be of JSON type object"]
        verdict = self._verdicts.get((id(obj), id(definition)))
        if verdict:
            return []
        if verdict is False and self._trying:
            return [f"Expected {show(obj)} to match {name}"]
        known = list(self.schema.ignore)
        type_property = self.schema.type_property
        if name is not None and type_property and name not in self.schema.type_exceptions:
            if obj.get(type_property) != name:
                return [f'Expected "{type_property}" to be "{name}" in {show(obj)}']
            known.append(type_property)
        self._scopes.append((obj, self._names(definition['expr'])))
        given = known[:]
        try:
            # Each member takes the first properties it can.  If that fails, see if there's another way to assign them.
            # If there isn't, these errors are the simplest explanation.
            errors = self._expr(obj, definition['expr'], known) + self._unknown(obj, known)
            if errors and verdict is None:
                found = self._assignable(obj, definition['expr'], given)
                if found:
                    errors = []
                elif found is None:
                    errors.append(f"Gave up looking for another way to assign the properties of {show(obj)}")
        finally:
            self._scopes.pop()
        self._verdicts[id(obj), id(definition)] = not errors
        return errors

    def _assignable(self, obj: dict, expr: Any, known: list[str]) -> bool | None:
        self._trying += 1
        try:
            return assignable(self._names, expr, list(obj), known,
                              lambda key, to: not self._expr(obj[key], to, []),
                              lambda key, name: not self._named(key, name, []))
        finally:
            self._trying -= 1

    @staticmethod
    def _unknown(obj: dict, known: list[str]) -> list[str]:
        return [f'Unexpected "{key}": {show(obj[key])}' for key in obj if key not in known]

    def _repeat(self, card: tuple[int, int | None], known: list[str], test) -> list[str]:
        """ Each success accounts for more properties, or else there are no more to be had """
        matched = 0
        while True:
            before = len(known)
            errors = test()
            progress = len(known) != before
            matched += progress
            if not progress or errors or matched == card[1]:
                break
        if progress and errors or card == ONE:
            return errors
        return [] if within(matched, card) else [f"Expected {self._count(card)} matches, saw {matched}" +
                                                 (f": {'; '.join(errors)}" if errors else "")]

    def _expr_reference(self, value: Any, expr: dict, known: list[str]) -> list[str]:
        return self._repeat(expr['card'], known, lambda: self._named(value, expr['id'], known))

    def _expr_property(self, obj: dict, expr: dict, known: list[str]) -> list[str]:
        def test() -> list[str]:
            names = ' or '.join(json.dumps(n) for n in expr['names'])
            free = [name for name in expr['names'] if name in obj and name not in known]
            errors = [f"Expected {names}, but something else in the definition has used it"
                      if any(name in obj for name in expr['names']) else f"Expected {names} in {show(obj)}"]
            for name in free:
                errors = self._within(name, self._expr(obj[name], expr['to'], []))
                if not errors:
                    known.append(name)
                    return []
            known.extend(free)
            return errors
        return self._repeat(expr['card'], known, test)

    def _expr_match(self, obj: dict, expr: dict, known: list[str]) -> list[str]:
        mentioned = self._scopes[-1][1]
        matched = [key for key in obj
                   if key not in known and key not in mentioned and not self._named(key, expr['from'], [])]
        errors = [] if within(len(matched), expr['card']) else \
            [f"Expected {self._count(expr['card'])} properties to match {describe(expr)}, saw {len(matched)}"]
        for key in matched:
            known.append(key)
            errors += self._within(key, self._expr(obj[key], expr['to'], []))
        return errors

    def _expr_list(self, obj: dict, expr: dict, known: list[str]) -> list[str]:
        errors = []
        for e in expr['exprs']:
            errors += self._expr(obj, e, known)
        return errors

    def _expr_or(self, value: Any, expr: dict, known: list[str]) -> list[str]:
        failures = []
        for e in expr['exprs']:
            attempt = known[:]
            errors = self._expr(value, e, attempt)
            if not errors:
                known += attempt[len(known):]
                return []
            failures.append(' and '.join(errors))
        return [f"No alternative matches {show(value)}:\n" + '\n'.join('| ' + f.replace('\n', '\n| ') for f in failures)]

    def _expr_epsilon(self, obj: dict, _, known: list[str]) -> list[str]:
        return self._unknown(obj, known)


def genargs() -> ArgumentParser:
    parser = ArgumentParser(prog="python -m pyjsg.validator", description="Validate JSON files against a JSG grammar")
    parser.add_argument("schema", help="JSG file: a path or a file:, http: or https: URL")
    parser.add_argument("json", nargs="+", help="JSON files")
    parser.add_argument("-l", "--list", action="store_true", help="List the files that fail without saying why")
    parser.add_argument("-v", "--verbose", action="store_true", help="Also list the files that pass")
    parser.add_argument("-e", "--lint-errors", action="store_true",
                        help="Stop if any definition in the schema can't be satisfied, instead of warning about it")
    return parser


def main(argv: list[str] | None = None) -> int:
    """ Return 1 if any file fails """
    opts = genargs().parse_args(argv)
    schema = JSGSchema.from_file(opts.schema)
    problems = lint(schema)
    for problem in problems:
        print(f"{opts.schema}: {problem}", file=sys.stderr)
    if problems and opts.lint_errors:
        return 1
    validator = JSGValidator(schema, lint='ignore')
    failed = False
    for name in opts.json:
        with open(name, encoding="utf-8") as f:
            errors = validator.validate(json.load(f))
        if errors:
            failed = True
            print(f"{name} failed" if opts.list else f"{name}: errors:\n" + "\n".join(errors))
        elif opts.verbose:
            print(f"{name} passed")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
