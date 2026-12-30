import math
import re
from decimal import Decimal
from typing import Any

from pyjsg.jsglib.jsg_validateable import JSGValidateable
from pyjsg.jsglib.loader import Logger


def as_double(value: int | float) -> float:
    """ JSON numbers are IEEE 754 doubles in JSG, as they are in JavaScript.  The ones that are too big are infinite. """
    try:
        return float(value)
    except OverflowError:
        return -math.inf if value < 0 else math.inf


def is_number(value: Any) -> bool:
    """ True for a JSON number, which bools and infinities aren't """
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(as_double(value))


def is_integer(value: Any) -> bool:
    """ True for a JSON number without a fractional part, however it's written: 17.0 is one """
    return is_number(value) and as_double(value).is_integer()


def text_of(value: str | int | float | bool) -> str:
    """ The text that a terminal has to match.  For a number, this is the canonical form in RFC 8785, section 3.2.2.3,
    which is what JavaScript writes. """
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return 'true' if value else 'false'
    double = as_double(value)
    if double == 0:
        return '0'                                      # -0.0 too
    sign, digits, exponent = Decimal(repr(double)).normalize().as_tuple()
    digits = ''.join(map(str, digits))
    point = len(digits) + exponent                      # where the decimal point goes in digits
    if len(digits) <= point <= 21:
        text = digits.ljust(point, '0')
    elif 0 < point <= 21:
        text = f"{digits[:point]}.{digits[point:]}"
    elif -6 < point <= 0:
        text = '0.' + '0' * -point + digits
    else:
        text = f"{digits[0]}{'.' if len(digits) > 1 else ''}{digits[1:]}e{point - 1:+d}"
    return '-' + text if sign else text


class JSGPattern:
    """
    A lexerRuleBlock
    """
    def __init__(self, pattern: str):
        """
        Compile and record a match pattern

        :param pattern: regular expression
        """
        self.pattern_re = re.compile(pattern, flags=re.DOTALL)

    def __str__(self):
        return self.pattern_re.pattern

    def matches(self, txt: str) -> bool:
        """Determine whether txt matches pattern

        :param txt: text to check
        :return: True if match
        """
        return self.pattern_re.fullmatch(txt) is not None


class JSGPatternedValMeta(type):
    pattern: JSGPattern | None
    python_type: type | tuple[type]

    def __instancecheck__(self, instance) -> bool:
        return isinstance(instance, self.python_type) and (self.pattern is None or self.pattern.matches(str(instance)))


class JSGPatterned(JSGValidateable, metaclass=JSGPatternedValMeta):
    pattern: JSGPattern | None = None

    def __init__(self, val: Any) -> None:
        if not isinstance(val, type(self)):
            raise ValueError(f'Invalid {self._class_name} value: "{val}"')

    def _is_valid(self, log: Logger | None = None) -> bool:
        return True

    @property
    def val(self) -> Any:
        return self


class JSGString(str, JSGPatterned):
    """ A lexerRuleSpec implementation that only matches strings, which is what modules generated before JSGText use """
    pattern: JSGPattern | None = None
    python_type = str


class JSGTextMeta(JSGPatternedValMeta):
    def __instancecheck__(self, instance) -> bool:
        return (isinstance(instance, (str, bool)) or is_number(instance)) and \
            (self.pattern is None or self.pattern.matches(text_of(instance)))


class JSGText(JSGString, metaclass=JSGTextMeta):
    """
    A lexerRuleSpec implementation.  Terminals match the text of strings, numbers and booleans.  The latter two keep
    their type: JSGText(5) is 5.
    """
    def __new__(cls, val: Any):
        if isinstance(val, (int, float)) and isinstance(val, cls):
            return val
        return super().__new__(cls, val)


class String(JSGString):
    """ Implementation of JSG @string type """
    pass


class Number(float, JSGPatterned):
    """ Implementation of JSG @number type """
    pattern = JSGPattern(r'-?(0|[1-9][0-9]*)(.[0-9]+)?([eE][+-]?[0-9]+)?')
    python_type = (int, float, str)

    @property
    def val(self) -> int | float:
        return int(self) if Integer.pattern.matches(str(self)) else self


class Integer(int, JSGPatterned):
    """ Implementation of JSG @int type """
    pattern = JSGPattern(r'-?(0|[1-9][0-9]*)')
    python_type = (int, str)

    def __new__(cls, v):
        if isinstance(v, bool) or not isinstance(v, Integer):
            raise ValueError(f"Invalid {cls.__name__} value: {v}")
        return super().__new__(cls, v)


class Boolean(JSGValidateable, metaclass=JSGPatternedValMeta):
    true_pattern = JSGPattern(r'[Tt]rue')
    false_pattern = JSGPattern(r'[Ff]alse')
    pattern = JSGPattern(r'{}|{}'.format(true_pattern, false_pattern))
    python_type = (int, str)

    def __new__(cls, v) -> bool:
        if not isinstance(v, cls):
            raise ValueError(f"Invalid {cls.__name__} value: {v}")

        return v if isinstance(v, bool) else cls.true_pattern.matches(str(v))

    def _is_valid(self, log: Logger | None = None) -> bool:
        return True


# The classes above also accept the text of a number or boolean, as they always have, and are still what modules that
# were generated earlier use.  These only accept the JSON type.

class JSONNumberMeta(JSGPatternedValMeta):
    def __instancecheck__(self, instance) -> bool:
        return is_number(instance) and (self.pattern is None or self.pattern.matches(text_of(instance)))


class JSONNumber(Number, metaclass=JSONNumberMeta):
    """ Implementation of JSG @number type """
    pattern = None


class JSONIntegerMeta(JSGPatternedValMeta):
    def __instancecheck__(self, instance) -> bool:
        return is_integer(instance) and (self.pattern is None or self.pattern.matches(text_of(instance)))


class JSONInteger(Integer, metaclass=JSONIntegerMeta):
    """ Implementation of JSG @int type: a number without a fractional part, however it's written """
    pattern = None

    def __new__(cls, v):
        if not isinstance(v, cls):
            raise ValueError(f"Invalid {cls.__name__} value: {v}")
        return int.__new__(cls, v)


class JSONBooleanMeta(JSGPatternedValMeta):
    def __instancecheck__(self, instance) -> bool:
        return isinstance(instance, bool) and (self.pattern is None or self.pattern.matches(text_of(instance)))


class JSONBoolean(Boolean, metaclass=JSONBooleanMeta):
    """ Implementation of JSG @bool type """
    pattern = None
