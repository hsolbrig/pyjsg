"""
JSG text -> the abstract syntax that https://github.com/ericprud/jsg uses, as plain dictionaries.

A definition is one of
    {'type': 'object', 'expr': properties}
    {'type': 'array', 'of': type, 'card': card} or {'type': 'array', 'seq': [{'of', 'card'}, ...]}, both with 'includes'
    {'type': 'map', 'from': name of a terminal, 'to': type}
    {'type': 'rule', 'expr': properties or type}
    {'type': 'terminal', 'regexp': compiled pattern or None, 'kind': JSON type or None}
Where a type is expected, any of these can appear without a name. A card is a (minimum, maximum or None) tuple.
"""
import re
from collections.abc import Iterator

from antlr4 import CommonTokenStream, InputStream
from antlr4.error.ErrorListener import ErrorListener

from pyjsg.parser.jsgLexer import jsgLexer
from pyjsg.parser.jsgParser import jsgParser
from pyjsg.parser_impl.jsg_load import load as load_url, Loader, location_to_url

ONE = (1, 1)
ANY_NUMBER = (0, None)


class JSGSyntaxError(ValueError):
    pass


class _Errors(ErrorListener):
    def __init__(self):
        self.errors = []

    def syntaxError(self, recognizer, offending_symbol, line, column, msg, e):
        self.errors.append(f"line {line}:{column} {msg}")


def parse_tree(text: str) -> jsgParser.DocContext:
    listener = _Errors()
    lexer = jsgLexer(InputStream(text))
    parser = jsgParser(CommonTokenStream(lexer))
    for recognizer in (lexer, parser):
        recognizer.removeErrorListeners()
        recognizer.addErrorListener(listener)
    doc = parser.doc()
    if listener.errors:
        raise JSGSyntaxError("\n".join(listener.errors))
    return doc


def unquote(token) -> str:
    return token.getText()[1:-1]


def name_of(ctx: jsgParser.NameContext) -> str:
    return unquote(ctx.STRING()) if ctx.STRING() else ctx.getText()


def terminal_name(ctx: jsgParser.LexerRuleSpecContext) -> str:
    return ctx.TERMINAL_DEF().getText()[:-1].strip()


def card_of(ctx: jsgParser.EbnfSuffixContext | None, default=ONE) -> tuple[int, int | None]:
    if ctx is None:
        return default
    if ctx.INT():
        low = int(ctx.INT(0).getText())
        return low, (int(ctx.INT(1).getText()) if len(ctx.INT()) > 1 else None) if ctx.COMMA() else low
    return {'?': (0, 1), '*': (0, None), '+': (1, None)}[ctx.getText()]


# ----------------------------------------------------------------------------------------------------- terminals

_ESCAPES = {'\\': '\\', 'b': '\b', 'n': '\n', 'r': '\r', 't': '\t'}
_CHARACTER = re.compile(r'\\u([0-9a-fA-F]+)|\\([\\bnrt])|(.)', re.DOTALL)


def characters(text: str) -> list[str]:
    """ The characters that a JSG string or character set stands for. \\u takes four digits, or more if that many are
    needed for a code point beyond FFFF. """
    rval = []
    for hexits, escape, plain in _CHARACTER.findall(text):
        if hexits:
            size = next((n for n in (6, 5) if len(hexits) >= n and 0xffff < int(hexits[:n], 16) <= 0x10ffff), 4)
            rval.append(chr(int(hexits[:size], 16)))
            rval += hexits[size:]
        else:
            rval.append(_ESCAPES[escape] if escape else plain)
    return rval


def charset_regexp(token: str) -> str:
    """ [...] as a Python regular expression, with nothing in it that Python would interpret differently """
    body = token[1:-1]
    negated = body.startswith('^')
    chars = characters(body[1:] if negated else body)
    parts = []
    i = 0
    while i < len(chars):
        if i + 2 < len(chars) and chars[i + 1] == '-':
            parts.append(f"{re.escape(chars[i])}-{re.escape(chars[i + 2])}")
            i += 3
        else:
            parts.append(re.escape(chars[i]))
            i += 1
    if not parts:
        return r'[\s\S]' if negated else r'[^\s\S]'
    return f"[{'^' if negated else ''}{''.join(parts)}]"


def literal_text(token: str) -> str:
    return "".join(characters(token[1:-1]))


def literal_regexp(token: str) -> str:
    return re.escape(''.join(characters(token[1:-1])))


class _Terminals:
    """ Terminals can refer to each other, in any order """
    def __init__(self, rules: dict[str, jsgParser.LexerRuleBlockContext]):
        self._rules = rules
        self._patterns: dict[str, str] = {}
        self._open: list[str] = []

    def pattern(self, name: str) -> str:
        if name not in self._patterns:
            if name not in self._rules:
                raise JSGSyntaxError(f"terminal {name} not found")
            if name in self._open:
                raise JSGSyntaxError(f"terminal {name} refers to itself")
            self._open.append(name)
            self._patterns[name] = self._alternatives(self._rules[name].lexerAltList())
            self._open.pop()
        return self._patterns[name]

    def _alternatives(self, ctx: jsgParser.LexerAltListContext) -> str:
        return '|'.join(self._sequence(alt) for alt in ctx.lexerAlt())

    def _sequence(self, ctx: jsgParser.LexerAltContext) -> str:
        return ''.join(self._element(e) for e in ctx.lexerElements().lexerElement()) if ctx.lexerElements() else ''

    def _element(self, ctx: jsgParser.LexerElementContext) -> str:
        atom = ctx.lexerAtom()
        if not atom:
            regexp = self._alternatives(ctx.lexerBlock().lexerAltList())
        elif atom.ANY():
            regexp = '.'
        elif atom.LEXER_CHAR_SET():
            regexp = charset_regexp(atom.getText())
        elif atom.lexerTerminal().STRING():
            regexp = literal_regexp(atom.getText())
        else:
            regexp = self.pattern(atom.getText())
        if not ctx.ebnfSuffix():
            return f"(?:{regexp})"
        low, high = card_of(ctx.ebnfSuffix())
        return f"(?:{regexp}){{{low},{'' if high is None else high}}}"


# ------------------------------------------------------------------------------------------------------- grammar

def element_name(elt: jsgParser.GrammarEltContext) -> str:
    if elt.lexerRuleSpec():
        return terminal_name(elt.lexerRuleSpec())
    return (elt.objectDef() or elt.arrayDef() or elt.ruleDef()).defName().getText()


def _tokens(ctx) -> Iterator[str]:
    for child in getattr(ctx, 'children', None) or []:
        yield from _tokens(child)
    if hasattr(ctx, 'getSymbol'):
        text = ctx.getText()
        yield f'"{text[1:-1]}"' if text[:1] == "'" else re.sub(r'\s+:$', ':', text)     # TERMINAL_DEF has the colon


class JSGSource:
    """ The definitions in a grammar and those that it imports, as they were parsed """

    def __init__(self, text: str, url: str | None, load: Loader | None, importing: tuple = ()):
        self.elements: dict[str, jsgParser.GrammarEltContext] = {}
        # Different definitions of the same name: [(tokens, URL)].  The first is used.
        self.versions: dict[str, list[tuple[list[str], str | None]]] = {}
        self.duplicates: list[tuple[str, str | None]] = []      # (name, URL if imported)
        self.ignored: list["JSGSource"] = []                    # imported grammars, whose directives have no effect
        self.url = url
        self.type_property: str | None = None
        self.type_exceptions: list[str] = []
        self.ignore: list[str] = []

        doc = parse_tree(text)
        imports = []
        for directive in doc.directive():
            if directive.typeDirective():
                ctx = directive.typeDirective()
                self.type_property = name_of(ctx.name())
                self.type_exceptions = \
                    [i.getText() for i in ctx.typeExceptions().idref()] if ctx.typeExceptions() else []
            elif directive.ignoreDirective():
                self.ignore = [name_of(n) for n in directive.ignoreDirective().name()]
            else:
                imports.append(unquote(directive.importDirective().STRING()))
        for elt in doc.grammarElt():
            name = element_name(elt)
            if name in self.elements:
                self.duplicates.append((name, url if importing else None))
            self.elements[name] = elt
            self.versions[name] = [(list(_tokens(elt)), url)]

        # Local definitions come first, so one of them is the start, and win
        local = set(self.elements)
        for ref in imports:
            if load is None:
                raise JSGSyntaxError(f'no loader for .IMPORT "{ref}"')
            imported = self._import(ref, load, importing or (url, ))
            self.duplicates += imported.duplicates
            self.ignored += [imported] + imported.ignored
            for name, elt in imported.elements.items():
                if name not in local:
                    self.elements.setdefault(name, elt)
                    versions = self.versions.setdefault(name, [])
                    for tokens, where in imported.versions[name]:
                        if not any(tokens == known for known, _ in versions):
                            versions.append((tokens, where))

    def _import(self, ref: str, load: Loader, importing: tuple) -> "JSGSource":
        url, text = load(ref, self.url)
        if url in importing:
            raise JSGSyntaxError(f"circular .IMPORT of {url}")
        try:
            imported = JSGSource(text, url, load, importing + (url, ))
            imported.patterns()                 # each grammar has to define the terminals that it uses
            return imported
        except JSGSyntaxError as e:
            if hasattr(e, 'imported_from'):
                raise
            error = JSGSyntaxError(f"in {url}: {e}")
            error.imported_from = url
            raise error from e

    def terminals(self) -> dict[str, jsgParser.LexerRuleBlockContext]:
        return {name: elt.lexerRuleSpec().lexerRuleBlock() for name, elt in self.elements.items() if elt.lexerRuleSpec()}

    def patterns(self) -> dict[str, str]:
        terminals = _Terminals(self.terminals())
        return {name: terminals.pattern(name) for name in self.terminals()}

    def problems(self) -> list[str]:
        """ What lint should say about imports and duplicates """
        rval = [f"{name}: defined more than once{f' in {url}' if url else ''}; the last definition is used"
                for name, url in self.duplicates]
        for name, versions in self.versions.items():
            if len(versions) > 1:
                urls = [str(url) for _, url in versions]
                rval.append(f"{name}: defined differently in {', '.join(urls[:-1])} and {urls[-1]}; "
                            f"the definition in {urls[0]} is used")
        for other in self.ignored:
            why = f"ignored in {other.url}: only directives in the main schema have an effect"
            if other.type_property is not None and not (
                    other.type_property == self.type_property and set(other.type_exceptions) <= set(self.type_exceptions)):
                rval.append(f".TYPE: {why}")
            if not set(other.ignore) <= set(self.ignore):
                rval.append(f".IGNORE: {why}")
        return list(dict.fromkeys(rval))        # a grammar can be imported by several others


class JSGSchema:
    """ A parsed grammar. `definitions` maps names to definitions; `start` is the name of the first one. """

    def __init__(self, text: str, url: str | None = None, load: Loader | None = load_url):
        """
        :param text: grammar
        :param url: URL or path of the grammar, which .IMPORTs are relative to.  Default: the current directory
        :param load: reads imported grammars
        """
        loaded: dict[tuple[str, str | None], tuple[str, str]] = {}

        def load_once(ref: str, base: str | None) -> tuple[str, str]:
            if (ref, base) not in loaded:
                loaded[ref, base] = load(ref, base)
            return loaded[ref, base]
        source = JSGSource(text, location_to_url(url), load and load_once)
        self.type_property = source.type_property
        self.type_exceptions = source.type_exceptions
        self.ignore = source.ignore
        self.elements = source.elements
        self.terminal_rules = source.terminals()
        self.problems = source.problems()
        self.definitions: dict[str, dict] = {}

        patterns = source.patterns()
        for name, elt in self.elements.items():
            if elt.objectDef():
                self.definitions[name] = self._object(elt.objectDef().objectExpr())
            elif elt.arrayDef():
                self.definitions[name] = self._array(elt.arrayDef().arrayExpr())
            elif elt.ruleDef():
                self.definitions[name] = {'type': 'rule', 'expr': self._rule(elt.ruleDef())}
            else:
                rule = self.terminal_rules[name]
                kind = rule.jsonType().getText()[1:] if rule.jsonType() else None
                # NAME : @int ; is any integer, not one without digits
                any_text = kind and rule.lexerAltList().getText() == ''
                self.definitions[name] = {'type': 'terminal', 'kind': kind,
                                          'regexp': None if any_text else re.compile(patterns[name], re.DOTALL)}
        self.start = next(iter(self.definitions), None)

    @classmethod
    def from_file(cls, location: str) -> "JSGSchema":
        """ Load a grammar from a path or a file:, http: or https: URL """
        url, text = load_url(str(location), None)
        return cls(text, url)

    # ---------------------------------------------------------------- properties
    @staticmethod
    def _list(exprs: list[dict]) -> dict:
        return exprs[0] if len(exprs) == 1 else {'type': 'list', 'exprs': exprs}

    @staticmethod
    def _open() -> dict:
        return {'type': 'match', 'from': '.', 'to': '.', 'card': ANY_NUMBER}

    def _members(self, members: list[jsgParser.MemberContext], opened: bool = False) -> dict:
        exprs = [self._pair(m.pairDef()) for m in members]
        if opened or members and members[-1].COMMA():
            exprs.append(self._open())
        return self._list(exprs) if exprs else {'type': 'epsilon'}

    def _object(self, ctx: jsgParser.ObjectExprContext) -> dict:
        if ctx.MAPSTO():
            return {'type': 'object', 'expr': {'type': 'match', 'from': '.', 'to': self._type(ctx.valueType()),
                                               'card': card_of(ctx.ebnfSuffix(), ANY_NUMBER)}}
        members = ctx.membersDef()
        if not members:
            return {'type': 'object', 'expr': {'type': 'epsilon'}}
        if members.COMMA():
            return {'type': 'object', 'expr': self._open()}
        alternatives = [self._members(members.member())]
        alternatives += [self._members(alt.member()) for alt in members.altMemberDef()]
        if members.lastComma():
            alternatives.append(self._open())
        if len(alternatives) > 1:
            return {'type': 'object', 'expr': {'type': 'or', 'exprs': alternatives}}
        only = alternatives[0]
        if only['type'] == 'match' and only['from'] != '.' and only['card'] == ANY_NUMBER:
            return {'type': 'map', 'from': only['from'], 'to': only['to']}
        return {'type': 'object', 'expr': only}

    def _pair(self, ctx: jsgParser.PairDefContext) -> dict:
        if ctx.idref():
            return {'type': 'reference', 'id': ctx.idref().getText(), 'card': card_of(ctx.ebnfSuffix())}
        return self._property(ctx.propertyDef())

    def _property(self, ctx: jsgParser.PropertyDefContext) -> dict:
        if ctx.ELLIPSIS():
            return self._open()
        if ctx.propertyGroup():
            return {'type': 'or', 'exprs': [self._list([self._property(p) for p in group.propertyDef()])
                                            for group in ctx.propertyGroup()]}
        to = self._type(ctx.valueType())
        if ctx.MAPSTO():
            name = ctx.ID() or ctx.LEXER_ID_REF() or ctx.ANY()
            return {'type': 'match', 'from': name.getText(), 'to': to, 'card': card_of(ctx.ebnfSuffix(), ANY_NUMBER)}
        names = [name_of(n) for n in ctx.name()]
        return {'type': 'property', 'names': names, 'to': to, 'card': card_of(ctx.ebnfSuffix())}

    # -------------------------------------------------------------------- types
    def _rule(self, ctx: jsgParser.RuleDefContext) -> dict | str:
        def alternative(alt: jsgParser.RuleAltContext):
            if alt.ruleValue():
                base = alt.ruleValue().idref()
                base = {'type': 'reference', 'id': base.getText(), 'card': ONE} if base \
                    else self._atom(alt.ruleValue().nonRefValueType())
                return self._except(base, alt.ruleValue().typeAtom())
            return self._members(alt.member(), alt.COMMA() is not None)
        alternatives = [alternative(alt) for alt in ctx.ruleAlt()]
        return {'type': 'or', 'exprs': alternatives} if len(alternatives) > 1 else alternatives[0]

    def _except(self, base, others: list[jsgParser.TypeAtomContext]):
        for other in others:
            base = {'type': 'except', 'base': base, 'not': self._ref_or_atom(other)}
        return base

    def _ref_or_atom(self, ctx: jsgParser.TypeAtomContext | jsgParser.ValueTypeContext):
        if ctx.idref():
            return {'type': 'reference', 'id': ctx.idref().getText(), 'card': ONE}
        return self._atom(ctx.nonRefValueType())

    def _type(self, ctx: jsgParser.ValueTypeContext):
        return self._except(self._ref_or_atom(ctx), ctx.typeAtom())

    def _atom(self, ctx: jsgParser.NonRefValueTypeContext):
        if ctx.LEXER_ID_REF():
            return {'type': 'reference', 'id': ctx.getText(), 'card': ONE}
        if ctx.STRING():
            return {'type': 'constant', 'value': unquote(ctx.STRING())}
        if ctx.INT():
            low = int(ctx.INT(0).getText())
            if not ctx.RANGE():
                return {'type': 'constant', 'value': low}
            return {'type': 'range', 'card': (low, int(ctx.INT(1).getText()) if len(ctx.INT()) > 1 else None)}
        if ctx.DOLLAR():
            return {'type': 'valueOf', 'id': name_of(ctx.name())}
        if ctx.builtinValueType():
            text = ctx.getText()
            return text if text == '.' else {'type': 'kind', 'kind': text[1:]}
        if ctx.objectExpr():
            return self._object(ctx.objectExpr())
        if ctx.arrayExpr():
            return self._array(ctx.arrayExpr())
        return {'type': 'or', 'exprs': [self._type(t) for t in ctx.typeAlternatives().valueType()]}

    def _array(self, ctx: jsgParser.ArrayExprContext) -> dict:
        def part(members: jsgParser.ArrayMembersContext, default) -> dict:
            types = [self._type(t) for t in members.valueType()]
            return {'of': types[0] if len(types) == 1 else {'type': 'or', 'exprs': types},
                    'card': card_of(members.ebnfSuffix(), default)}
        members = ctx.arrayMembers()
        rval = {'type': 'array', 'includes': [part(i.arrayMembers(), (1, None)) for i in ctx.arrayIncludes()]}
        if len(members) == 1:
            rval.update(part(members[0], ANY_NUMBER))
        else:
            rval['seq'] = [part(m, ONE) for m in members]
        return rval


