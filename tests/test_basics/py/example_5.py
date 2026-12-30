import typing
import pyjsg.jsglib as jsg

# .TYPE and .IGNORE settings
_CONTEXT = jsg.JSGContext()
_CONTEXT.TYPE_EXCEPTIONS.append("doc")


class _Anon1(jsg.String):
    pattern = jsg.JSGPattern(r'\*')


class NAME(jsg.JSGText):
    pattern = jsg.JSGPattern(r'.*')


class TEMPLATE(jsg.JSGText):
    pattern = jsg.JSGPattern(r'\{.*\}')


class doc(jsg.JSGObject):
    _reference_types = []
    _members = {'street': jsg.ArrayFactory('street', _CONTEXT, typing.Union[_Anon1, NAME, TEMPLATE], 2, None)}
    _strict = True

    def __init__(self,
                 street: list[typing.Union[str, str, str]] = None,
                 **_kwargs: dict[str, object]):
        super().__init__(_CONTEXT, **_kwargs)
        self.street = street


_CONTEXT.NAMESPACE = locals()
