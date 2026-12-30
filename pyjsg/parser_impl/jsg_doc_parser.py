import datetime

from pyjsg.parser.jsgParser import *
from pyjsg.parser_impl import __version__
from pyjsg.parser_impl.jsg_arrayexpr_parser import JSGArrayExpr
from pyjsg.parser_impl.jsg_lexerruleblock_parser import JSGLexerRuleBlock
from pyjsg.parser_impl.jsg_objectexpr_parser import JSGObjectExpr
from pyjsg.parser_impl.jsg_valuetype_parser import JSGValueType

from pyjsg.parser.jsgParserVisitor import jsgParserVisitor
from pyjsg.parser_impl.jsg_doc_context import JSGDocContext, JSGForwardRef
from pyjsg.parser_impl.jsg_schema import terminal_name
from .parser_utils import as_token, as_tokens, quoted

# Outermost python template
#
_jsg_python_template = '''{header}import typing
import pyjsg.jsglib as jsg
{original_shex}
# .TYPE and .IGNORE settings
_CONTEXT = jsg.JSGContext(){body}

_CONTEXT.NAMESPACE = locals()
'''

# Header is used by template if requested
_jsg_python_header = '''# Auto generated from {infile} by PyJSG version {version}
# Generation date: {gendate}
#
'''


class JSGDocParser(jsgParserVisitor):
    def __init__(self, context: JSGDocContext | None = None):
        jsgParserVisitor.__init__(self)
        self._context = JSGDocContext() if context is None else context
        self.text: str = ""
        self._value_rules: set[str] = set()

    def as_python(self, infile, include_original_shex: bool=False, emit_header: bool=True):
        """ Return the python representation of the document """
        self._context.resolve_circular_references()            # add forwards for any circular entries
        body = ''
        for k in self._context.ordered_elements():
            v = self._context.grammarelts[k]
            if isinstance(v, (JSGLexerRuleBlock, JSGObjectExpr)):
                body += v.as_python(k)
                if isinstance(v, JSGObjectExpr) and not self._context.has_typeid:
                    self._context.directives.append(f'_CONTEXT.TYPE_EXCEPTIONS.append("{k}")')
            elif isinstance(v, JSGForwardRef):
                pass
            elif isinstance(v, (JSGValueType, JSGArrayExpr)):
                body += f"\n\n\n{k} = {v.signature_type()}"
            else:
                raise NotImplementedError("Unknown grammar elt for {}".format(k))
            self._context.forward_refs.pop(k, None)

        body = '\n' + '\n'.join(self._context.directives) + body
        header = _jsg_python_header.format(infile=infile,
                                           version=__version__,
                                           gendate=datetime.datetime.now().strftime("%Y-%m-%d %H:%M")) \
            if emit_header else ''
        return _jsg_python_template.format(header=header,
                                           original_shex='# ' + self.text if include_original_shex else "",
                                           body=body)

    def undefined_tokens(self) -> list[str]:
        """
        Return a list of undefined tokens
        :return:
        """
        return sorted(self._context.undefined_entries())

    # ****************************
    # Directives
    # ****************************
    def visitDoc(self, ctx: jsgParser.DocContext, elements: list[jsgParser.GrammarEltContext] | None = None):
        """ elements: the definitions, if some of them are imported """
        self.text = ctx.getText()
        if elements is None:
            elements = ctx.grammarElt()
        self._value_rules = value_rules(elements)
        for child in ctx.directive() + elements:
            self.visit(child)

    def visitTypeDirective(self, ctx: jsgParser.TypeDirectiveContext):
        """ typeDirective: TYPE name typeExceptions? SEMI """
        self._context.directives.append(f'_CONTEXT.TYPE = {quoted(as_token(ctx.name()))}')
        self._context.has_typeid = True
        self.visitChildren(ctx)

    def visitTypeExceptions(self, ctx: jsgParser.TypeExceptionsContext):
        """ typeExceptions: DASH idref+ """
        for tkn in as_tokens(ctx.idref()):
            self._context.directives.append('_CONTEXT.TYPE_EXCEPTIONS.append("{}")'.format(tkn))

    def visitIgnoreDirective(self, ctx: jsgParser.IgnoreDirectiveContext):
        """ ignoreDirective: IGNORE name* SEMI """
        for name in as_tokens(ctx.name()):
            self._context.directives.append(f'_CONTEXT.IGNORE.append({quoted(name)})')

    def visitImportDirective(self, ctx: jsgParser.ImportDirectiveContext):
        """ visitDoc gets the definitions that this refers to """

    # ****************************
    # JSON object definition
    # ****************************
    def visitObjectDef(self, ctx: jsgParser.ObjectDefContext):
        """ objectDef: defName objectExpr """
        name = as_token(ctx.defName())
        self._context.grammarelts[name] = JSGObjectExpr(self._context, ctx.objectExpr(), name)

    # ****************************
    # JSON array definition
    # ****************************
    def visitArrayDef(self, ctx: jsgParser.ArrayDefContext):
        """ arrayDef : defName arrayExpr """
        self._context.grammarelts[as_token(ctx.defName())] = JSGArrayExpr(self._context, ctx.arrayExpr())

    # ************************
    # Rule: either a set of properties, which acts as an abstract object, or a type of value
    # ************************
    def visitRuleDef(self, ctx: jsgParser.RuleDefContext):
        """ ruleDef: defName EQUALS ruleAlt (BAR ruleAlt)* SEMI """
        name = as_token(ctx.defName())
        self._context.grammarelts[name] = JSGValueType(self._context, ctx) if name in self._value_rules \
            else JSGObjectExpr(self._context, ctx, name)

    # ************************
    # Lexer Rule
    # ************************
    def visitLexerRuleSpec(self, ctx: jsgParser.LexerRuleSpecContext):
        """ lexerRuleSpec: TERMINAL_DEF lexerRuleBlock SEMI """
        self._context.grammarelts[terminal_name(ctx)] = JSGLexerRuleBlock(self._context, ctx.lexerRuleBlock())


def lone_idref(alt: jsgParser.RuleAltContext) -> str | None:
    """ The reference in an alternative that is just that, which can be to a type or to a rule with properties """
    if len(alt.member()) != 1 or alt.member(0).COMMA():
        return None
    pair = alt.member(0).pairDef()
    return as_token(pair) if pair.idref() and not pair.ebnfSuffix() else None


def value_rules(elements: list[jsgParser.GrammarEltContext]) -> set[str]:
    """ Return the names of the rules that stand for a type of value rather than for a set of properties """
    rules: dict[str, jsgParser.RuleDefContext] = {}
    values: set[str] = set()                # everything that is a type of value but not an object
    for elt in elements:
        if elt.ruleDef():
            rules[as_token(elt.ruleDef().defName())] = elt.ruleDef()
        elif elt.arrayDef():
            values.add(as_token(elt.arrayDef().defName()))
        elif elt.lexerRuleSpec():
            values.add(terminal_name(elt.lexerRuleSpec()))

    used_as_type: set[str] = set()

    def find_types(ctx):
        if isinstance(ctx, (jsgParser.ValueTypeContext, jsgParser.TypeAtomContext)) and ctx.idref():
            used_as_type.add(as_token(ctx))
        for child in getattr(ctx, 'children', None) or []:
            find_types(child)
    for elt in elements:
        find_types(elt)

    # These consist of references, so what they are depends on the other rules
    undecided = {}
    for name, rule in rules.items():
        refs = [lone_idref(alt) for alt in rule.ruleAlt()]
        if any(alt.ruleValue() for alt in rule.ruleAlt()):
            values.add(name)
            used_as_type.update(ref for ref in refs if ref)
        elif all(refs):
            undecided[name] = refs
    changed = True
    while changed:
        changed = False
        for name, refs in list(undecided.items()):
            properties = any(ref in rules and ref not in values and ref not in undecided for ref in refs)
            if not properties and (name in used_as_type or any(ref in values for ref in refs)):
                values.add(name)
                used_as_type.update(refs)
                del undecided[name]
                changed = True
    return values & rules.keys()
