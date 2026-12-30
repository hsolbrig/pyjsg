import typing
import pyjsg.jsglib as jsg

# .TYPE and .IGNORE settings
_CONTEXT = jsg.JSGContext()



class BOOL(jsg.JSGText):
    pattern = jsg.JSGPattern(r'true|false')


class INTEGER(jsg.JSGText):
    pattern = jsg.JSGPattern(r'[+-]?[0-9]+')


class DECIMAL(jsg.JSGText):
    pattern = jsg.JSGPattern(r'[+-]?[0-9]*\.[0-9]+')


class STRING(jsg.JSGText):
    pattern = jsg.JSGPattern(r'.*')


class PN_CHARS_BASE(jsg.JSGText):
    pattern = jsg.JSGPattern(r'[A-Z]|[a-z]|[À-Ö]|[Ø-ö]|[ø-˿]|[Ͱ-ͽ]|[Ϳ-῿]|[‌-‍]|[⁰-↏]|[Ⰰ-⿯]|[、-퟿]|[豈-﷏]|[ﷰ-�]|[𐀀-󯿿]')


class HEX(jsg.JSGText):
    pattern = jsg.JSGPattern(r'[0-9]|[A-F]|[a-f]')


class EXPONENT(jsg.JSGText):
    pattern = jsg.JSGPattern(r'[eE][+-]?[0-9]+')


class LANGTAG(jsg.JSGText):
    pattern = jsg.JSGPattern(r'@[a-zA-Z]+(\-[a-zA-Z0-9]+)*')


class DOUBLE(jsg.JSGText):
    pattern = jsg.JSGPattern(r'[+-]?([0-9]+\.[0-9]*({EXPONENT})|\.[0-9]+({EXPONENT})|[0-9]+({EXPONENT}))'.format(EXPONENT=EXPONENT.pattern))


class PN_CHARS_U(jsg.JSGText):
    pattern = jsg.JSGPattern(r'({PN_CHARS_BASE})|_'.format(PN_CHARS_BASE=PN_CHARS_BASE.pattern))


class UCHAR(jsg.JSGText):
    pattern = jsg.JSGPattern(r'\\u({HEX})({HEX})({HEX})({HEX})|\\U({HEX})({HEX})({HEX})({HEX})({HEX})({HEX})({HEX})({HEX})'.format(HEX=HEX.pattern))


class IRI(jsg.JSGText):
    pattern = jsg.JSGPattern('([\\~\x00-\\ \\\\\\{{\\}}<>"\\|\\^`]|({UCHAR}))*'.format(UCHAR=UCHAR.pattern))


class PN_CHARS(jsg.JSGText):
    pattern = jsg.JSGPattern(r'({PN_CHARS_U})|\-|[0-9]|·|[̀-ͯ]|[‿-⁀]'.format(PN_CHARS_U=PN_CHARS_U.pattern))


class BNODE(jsg.JSGText):
    pattern = jsg.JSGPattern(r'_:(({PN_CHARS_U})|[0-9])((({PN_CHARS})|\.)*({PN_CHARS}))?'.format(PN_CHARS=PN_CHARS.pattern, PN_CHARS_U=PN_CHARS_U.pattern))


class PN_PREFIX(jsg.JSGText):
    pattern = jsg.JSGPattern(r'({PN_CHARS_BASE})((({PN_CHARS})|\.)*({PN_CHARS}))?'.format(PN_CHARS=PN_CHARS.pattern, PN_CHARS_BASE=PN_CHARS_BASE.pattern))

_CONTEXT.NAMESPACE = locals()
