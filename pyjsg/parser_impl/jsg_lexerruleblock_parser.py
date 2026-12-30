from __future__ import annotations
import re

from pyjsg.parser_impl.jsg_builtinvaluetype_parser import JSGBuiltinValueType
from pyjsg.parser_impl.parser_utils import JSGUnsupported, as_token, raw_literal
from pyjsg.parser_impl.jsg_schema import characters, charset_regexp
from pyjsg.parser.jsgParser import *

from pyjsg.parser.jsgParserVisitor import jsgParserVisitor
from pyjsg.parser_impl.jsg_doc_context import JSGDocContext, PythonGeneratorElement

python_template = """


class {name}({base_type}):
    pattern = {pattern}"""

# Character sets that mean the same in JSG and in Python
_plain_charset = re.compile(r'\[\^?[^\\\[^&|~]+\]')


class JSGLexerRuleBlock(jsgParserVisitor, PythonGeneratorElement):

    def __init__(self, context: JSGDocContext, ctx: jsgParser.lexerRuleBlock | None = None,
                 base_type: str = "jsg.JSGText") -> None:
        self._context = context

        self._parts: list[tuple[str, bool]] = []        # text, and whether it's the name of another rule
        self._base_type = base_type
        self._ruleTokens: set[str] = set()
        self._jsontype: JSGBuiltinValueType | None = None
        self.text = ""

        if ctx:
            self.text = ctx.getText()
            self.visit(ctx)

    @property
    def _rulePattern(self) -> str:
        """ The regular expression, with {NAME} where another rule's pattern goes """
        return ''.join(f"{{{text}}}" if is_ref else text for text, is_ref in self._parts)

    def _pattern(self) -> str:
        """ Python for the pattern """
        if not self._ruleTokens:
            return f"jsg.JSGPattern({raw_literal(self._rulePattern)})"
        template = ''.join(f"{{{text}}}" if is_ref else text.replace('{', '{{').replace('}', '}}')
                           for text, is_ref in self._parts)
        args = ', '.join(f'{v}={v}.pattern' for v in sorted(self._ruleTokens))
        return f"jsg.JSGPattern({raw_literal(template)}.format({args}))"

    def __str__(self):
        return f"pattern: r'{self._rulePattern}'"

    def dependency_list(self) -> list[str]:
        return list(self._ruleTokens)

    def members_entries(self, all_are_optional: bool=False) -> list[tuple[str, str]]:
        return []

    def python_type(self) -> str:
        return 'str'

    def signature_type(self) -> str:
        if self._jsontype:
            return self._jsontype.signature_type()
        return self._pattern()

    def reference_type(self) -> str:
        return self.signature_type()

    def mt_value(self) -> str:
        return "None"

    def as_python(self, name: str) -> str:
        """ Return the python representation """
        # NAME : @int ; is any integer
        pattern = f"{self._jsontype.signature_type()}.pattern" if self._jsontype and not self._parts \
            else self._pattern()
        base_type = self._jsontype.signature_type() if self._jsontype else self._base_type
        return python_template.format(name=name, base_type=base_type, pattern=pattern)

    # ***************
    #   Visitors
    # ***************
    def visitJsonType(self, ctx: jsgParser.JsonTypeContext):
        if ctx.JSON_OBJECT() or ctx.JSON_ARRAY() or ctx.JSON_NULL() and not self._parts:
            raise JSGUnsupported(f"terminals of type {ctx.getText()}")
        self._jsontype = JSGBuiltinValueType(self._context, ctx)

    def visitLexerAltList(self, ctx: jsgParser.LexerAltListContext):
        """ lexerAltList: lexerAlt (LBAR lexerAlt)* """
        altlist = ctx.lexerAlt()
        self.visit(altlist[0])
        for alt in altlist[1:]:
            self._add('|')
            self.visit(alt)

    def visitLexerElement(self, ctx: jsgParser.LexerElementContext):
        """ lexerElement: lexerAtom ebnfSuffix? | lexerBlock ebnfSuffix? """
        self.visitChildren(ctx)
        if ctx.ebnfSuffix():
            self._add(ctx.ebnfSuffix().getText())

    def visitLexerBlock(self, ctx: jsgParser.LexerBlockContext):
        """ lexerBlock: OPREN lexeraltList CPREN """
        self._add('(')
        self.visitChildren(ctx)
        self._add(')')

    def visitLexerAtom(self, ctx: jsgParser.LexerAtomContext):
        """ lexerAtom : lexerTerminal | LEXER_CHAR_SET | ANY """
        if ctx.ANY():
            self._add('.')
        elif ctx.LEXER_CHAR_SET():
            text = ctx.getText()
            self._add(text if _plain_charset.fullmatch(text) else charset_regexp(text))
        else:
            self.visitChildren(ctx)

    def visitLexerTerminal(self, ctx: jsgParser.LexerTerminalContext):
        """ terminal: LEXER_ID | STRING  """
        if ctx.LEXER_ID():
            # Substitute LEXER_ID with its string equivalent - "{LEXER_ID}".format(LEXER_ID=LEXER_ID.pattern)
            idtoken = as_token(ctx)
            self._add('(')
            self._parts.append((idtoken, True))
            self._add(')')
            self._ruleTokens.add(idtoken)
        else:
            self.add_string(ctx.getText()[1:-1], False)

    def _add(self, text: str) -> None:
        self._parts.append((text, False))

    def add_string(self, pattern: str, parens: bool) -> None:
        self._add(('(' if parens else '') + re.escape(''.join(characters(pattern))) + (')' if parens else ''))

    def add_strings(self, patterns: list[str]):
        self.add_string(patterns[0], len(patterns) > 1)
        for p in patterns[1:]:
            self._add("|")
            self.add_string(p, True)
