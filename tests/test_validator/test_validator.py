import json
import os
import threading
import warnings
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin

import pytest

from pyjsg import jsglib as jsg
from pyjsg.jsglib.jsg_strings import text_of
from pyjsg.parser_impl.jsg_assign import JSGWarning, lint
from pyjsg.parser_impl.generate_python import generate
from pyjsg.parser_impl.jsg_schema import JSGSchema, JSGSyntaxError
from pyjsg.parser_impl.parser_utils import JSGUnsupported
from pyjsg.validate_json import JSGPython
from pyjsg.validator import JSGValidator, main

# This is a copy of https://github.com/ericprud/jsg/blob/main/test/conformance.json, which the JavaScript
# implementation is also tested against.
with open(os.path.join(os.path.dirname(__file__), 'conformance.json'), encoding='utf-8') as f:
    conformance = json.load(f)


@pytest.mark.parametrize("case", conformance, ids=[c['title'] for c in conformance])
def test_conformance(case):
    def load(ref, base):
        url = urljoin(base, ref)
        return url, case['imports'][url]
    schema = JSGSchema(case['grammar'], case.get('url'), load)
    assert lint(schema) == case.get('lint', [])
    validator = JSGValidator(schema, lint='ignore')
    for data in case['passes']:
        assert validator.validate(data) == [], data
    for data in case['fails']:
        assert validator.validate(data), data


def test_messages():
    validator = JSGValidator('D { a:[N+] ... } N : [0-9]+ ;')
    assert validator.validate({'a': [1, 'x']}) == ['a: 1: Expected "x" to match N']
    assert validator.validate({}) == ['Expected "a" in {}']


def test_lint(tmp_path, capsys):
    bad = 'D { a:.{2} }'
    with pytest.warns(JSGWarning, match="can't be satisfied"):
        JSGValidator(bad)
    with pytest.raises(ValueError, match="can't be satisfied"):
        JSGValidator(bad, lint='error')
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        JSGValidator(bad, lint='ignore')
    schema, data = tmp_path / 'bad.jsg', tmp_path / 'data.json'
    schema.write_text('D { a:.* }')
    data.write_text('{}')
    assert main([str(schema), str(data)]) == 0
    assert "can't repeat" in capsys.readouterr().err
    assert main(['-e', str(schema), str(data)]) == 1


def test_repeated_properties_in_classes():
    with pytest.warns(JSGWarning, match="can't repeat"):
        schema = JSGPython('D { a:@int* b:@int+ }')
    assert schema.conforms('{"a": 1, "b": 2}').success
    assert schema.conforms('{"b": 2}').success
    assert not schema.conforms('{"a": [1], "b": 2}').success
    assert not schema.conforms('{"a": 1}').success
    with pytest.raises(JSGUnsupported, match='nothing can satisfy'):
        JSGPython('D { a:@int{2} }')


def test_assignment():
    validator = JSGValidator('D { r home:. } r = home:. | work:. ;')
    assert validator.validate({'home': 1}) == ['Expected "home", but something else in the definition has used it']
    names = [f'k{i}' for i in range(20)]
    choice = ' | '.join(f'{n}:.' for n in names)
    errors = JSGValidator(f'D {{ r* s* }} r = {choice} ; s = {choice} ;').validate({n: 1 for n in names + ['other']})
    assert errors[-1].startswith('Gave up')


def test_syntax_error():
    with pytest.raises(JSGSyntaxError, match='line 1:4'):
        JSGValidator('D { = }')


def test_import(tmp_path, capsys):
    (tmp_path / 'lib').mkdir()
    (tmp_path / 'lib' / 'a.jsg').write_text('.IMPORT "b.jsg"; A { b:B } N : [a-z]+ ;')
    (tmp_path / 'lib' / 'b.jsg').write_text('B { n:N } N : "unused" ;')
    main_jsg = tmp_path / 'main.jsg'
    main_jsg.write_text('.IMPORT "lib/a.jsg"; D { a:A } N : [0-9]+ ;')
    good, bad = tmp_path / 'good.json', tmp_path / 'bad.json'
    good.write_text('{"a": {"b": {"n": 1}}}')
    bad.write_text('{"a": {"b": {"n": "x"}}}')
    assert main([str(main_jsg), str(good), '-v']) == 0
    assert capsys.readouterr().out == f"{good} passed\n"
    assert main([str(main_jsg), str(good), str(bad)]) == 1
    assert capsys.readouterr().out == f'{bad}: errors:\na: b: n: Expected "x" to match N\n'


def test_circular_import(tmp_path):
    (tmp_path / 'a.jsg').write_text('.IMPORT "b.jsg"; A { }')
    (tmp_path / 'b.jsg').write_text('.IMPORT "a.jsg"; B { }')
    with pytest.raises(JSGSyntaxError, match='circular'):
        JSGValidator.from_file(str(tmp_path / 'a.jsg'))


class Handler(SimpleHTTPRequestHandler):
    """ Redirects from /moved/ to / """
    def do_GET(self):
        if self.path.startswith('/moved/'):
            self.send_response(302)
            self.send_header('Location', self.path[6:])
            self.end_headers()
        else:
            super().do_GET()

    def log_message(self, *args):
        pass


@pytest.fixture
def web(tmp_path):
    """ URL of a server for tmp_path """
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(Handler, directory=str(tmp_path))) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f'http://127.0.0.1:{server.server_port}/'
        server.shutdown()


def test_import_locations(tmp_path, web, monkeypatch):
    """ It doesn't matter where a grammar is loaded from """
    (tmp_path / 'lib').mkdir()
    (tmp_path / 'main.jsg').write_text('.IMPORT "lib/b%20c.jsg"; D { b:B }')
    (tmp_path / 'lib' / 'b c.jsg').write_text('.IMPORT "../n.jsg"; B { n:N }')
    (tmp_path / 'n.jsg').write_text('N : [0-9]+ ;')
    (tmp_path / 'web.jsg').write_text(f'.IMPORT "{web}main.jsg"; E {{ }}')
    monkeypatch.chdir(tmp_path)
    file = tmp_path.as_uri() + '/'
    text = (tmp_path / 'main.jsg').read_text()
    validators = [JSGValidator.from_file(location, lint='error') for location in (
        'main.jsg', './lib/../main.jsg', tmp_path / 'main.jsg', file + 'main.jsg', web + 'main.jsg', web + 'moved/main.jsg')]
    validators += [JSGValidator(text, base, lint='error') for base in (
        None, 'other.jsg', file, file + 'other.jsg', web, web + 'other.jsg')]
    for validator in validators:
        assert validator.validate({'b': {'n': '1'}}) == []
        assert validator.validate({'b': {'n': 'x'}})
    assert list(JSGSchema.from_file('web.jsg').definitions) == ['E', 'D', 'B', 'N']
    for location in ('./main.jsg', file + 'main.jsg', web + 'main.jsg', web + 'moved/main.jsg', text):
        classes = JSGPython(location)
        assert classes.conforms('{"b": {"n": "1"}}').success, location
        assert not classes.conforms('{"b": {"n": "x"}}').success, location


def test_import_failures(tmp_path, web):
    (tmp_path / 'lib').mkdir()
    for name, text in {'missing.jsg': '.IMPORT "lib/m.jsg"; D { }', 'lib/m.jsg': '.IMPORT "nowhere.jsg"; E { }',
                       'bad.jsg': '.IMPORT "lib/syntax.jsg"; D { }', 'lib/syntax.jsg': 'D { = }',
                       'local.jsg': '.IMPORT "file:///etc/hosts"; D { }', 'odd.jsg': '.IMPORT "data:,D{}"; D { }',
                       'p.jsg': '.IMPORT "q.jsg"; D { }', 'q.jsg': '.IMPORT "p.jsg"; E { }'}.items():
        (tmp_path / name).write_text(text)
    for base in (web, tmp_path.as_uri() + '/'):
        with pytest.raises(OSError, match=f"^can't load {base}lib/nowhere.jsg, imported by {base}lib/m.jsg: "):
            JSGSchema.from_file(base + 'missing.jsg')
        with pytest.raises(JSGSyntaxError, match=f"^in {base}lib/syntax.jsg: line 1:4"):
            JSGSchema.from_file(base + 'bad.jsg')
        with pytest.raises(ValueError, match='unsupported scheme'):
            JSGSchema.from_file(base + 'odd.jsg')
        with pytest.raises(JSGSyntaxError, match='circular'):
            JSGSchema.from_file(base + 'p.jsg')
    with pytest.raises(ValueError, match="can't import local files"):
        JSGSchema.from_file(web + 'local.jsg')
    with pytest.raises(OSError, match='404'):
        JSGSchema.from_file(web + 'none.jsg')


def test_import_in_generated_file(tmp_path, capsys):
    """ The generated module doesn't need the imported grammar any more, and includes types and properties from it """
    (tmp_path / 'lib').mkdir()
    (tmp_path / 'main.jsg').write_text('.IMPORT "lib/b.jsg"; D { props v:value } N : [0-9]+ ;')
    (tmp_path / 'lib' / 'b.jsg').write_text('.TYPE type; props = p:N ; value = N | B ; B { b:[N*] } N : [a-z]+ ;')
    generated = tmp_path / 'main.py'
    with pytest.warns(JSGWarning, match='.TYPE: ignored in file:'):
        assert generate([str(tmp_path / 'main.jsg'), '-o', str(generated), '-e']) == 0
    (tmp_path / 'lib' / 'b.jsg').unlink()
    classes = JSGPython(python=str(generated))
    assert classes.conforms('{"p": "1", "v": {"b": ["2"]}}').success
    assert not classes.conforms('{"p": "a", "v": "1"}').success
    assert generate([str(tmp_path / 'main.jsg')]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "can't load" in captured.err


# The same syntax in the Python classes

shared_syntax = '''.TYPE type;
// Terminals can come first, without @terminals.
NUM : [0-9]{1,3} ; S : 'it\\'s'? [a-z]* ;
D { a:n (b|c):NUM? facet* items:[NUM*] ... }
n = NUM | S | E ;           # a type
facet = min:NUM | max:NUM ; # properties
E { x:NUM }
'''.replace("'it\\'s'?", '"it\'s"?')


def test_classes():
    schema = JSGPython(shared_syntax)
    for good in ('{"type": "D", "a": 5, "b": "7", "items": []}', '{"type": "D", "a": "it\'s", "min": 1, "max": 2, "items": [1, "2"], "z": 0}',
                 '{"type": "D", "a": {"type": "E", "x": 1}, "items": []}'):
        assert schema.conforms(good).success, good
        assert json.loads(schema.json_obj._as_json) == json.loads(good)       # numbers are still numbers
    for bad in ('{"type": "D", "a": 5000, "items": []}', '{"type": "D", "a": "X", "items": []}', '{"type": "D", "a": 5, "items": 1}', '{"type": "D", "a": 5}', '[]'):
        assert not schema.conforms(bad).success, bad


@pytest.mark.parametrize("grammar", ['D { a:1..5 }', 'D { a:@string - "x" }', 'D { a:[@int, @int] }', 'D { a:true }',
                                     'D { a:@int NAME->@int } NAME : "x" .* ;'])
def test_unsupported_classes(grammar):
    with pytest.raises(JSGUnsupported, match='pyjsg.validator'):
        JSGPython(grammar)


def test_json_types_in_classes():
    """ The classes follow the same rules as the validator """
    types = {'@int': ('17', '17.0', '1.7e1', '-0.0', '1e300'), '@number': ('17', '17.0', '1.7e1', '17.5', '-0.0', '1e300'),
             '@bool': ('true', 'false'), '@string': ('"17"', '"true"', '""')}
    values = {v for passes in types.values() for v in passes} | {'1e400', '-1e400', '1' + '0' * 400, '[]', '{}'}
    for jsg_type, passes in types.items():
        grammar = f'D {{ a:{jsg_type} }}'
        classes, validator = JSGPython(grammar), JSGValidator(grammar)
        for value in values:
            text = f'{{"a": {value}}}'
            assert classes.conforms(text).success == (value in passes), (jsg_type, value)
            assert (validator.validate(json.loads(text)) == []) == (value in passes), (jsg_type, value)
            if value in passes:
                classes.conforms(text)
                assert json.loads(classes.json_obj._as_json) == json.loads(text)


@pytest.mark.parametrize('value,text', [(17.0, '17'), (-0.0, '0'), (1e20, '100000000000000000000'), (1e21, '1e+21'), (10**21, '1e+21'),
                                        (0.000001, '0.000001'), (1e-7, '1e-7'), (-1.5e-7, '-1.5e-7'), (123.456, '123.456'),
                                        (12345678901234567890, '12345678901234567000'), (5e-324, '5e-324'), (True, 'true')])
def test_canonical_text(value, text):
    assert text_of(value) == text


def test_older_modules_keep_their_types():
    assert isinstance('17', jsg.Integer) and isinstance('17', jsg.Number) and not isinstance(17.0, jsg.Integer)
    assert not isinstance('17', jsg.JSONInteger) and not isinstance('17', jsg.JSONNumber) and isinstance(17.0, jsg.JSONInteger)
    assert isinstance('true', jsg.Boolean) and not isinstance('true', jsg.JSONBoolean)


def test_quoting():
    """ Nothing in a grammar can end the string that it's in, in the generated Python """
    injected = "'+str(__import__('os').environ.update(PYJSG_INJECTED='1'))+'"
    for grammar in (f'D {{ "{injected}":@int }}', f'D {{ a:"{injected}" }}', f'D {{ a:TT }} TT : [{injected}]+ ;',
                    f'.TYPE "{injected}"; D {{ }}', f'.IGNORE "{injected}"; D {{ }}'):
        JSGPython(grammar)
        assert 'PYJSG_INJECTED' not in os.environ, grammar


def test_generated_classes_match_strings_only_if_older():
    """ Terminals match numbers too, but not in modules that were generated when they didn't """
    class Old(jsg.JSGString):
        pattern = jsg.JSGPattern(r'[0-9]+')

    class New(jsg.JSGText):
        pattern = jsg.JSGPattern(r'[0-9]+')
    assert isinstance('5', Old) and not isinstance(5, Old)
    assert isinstance('5', New) and isinstance(5, New) and New(5) == 5
    with pytest.raises(ValueError):
        Old(5)
