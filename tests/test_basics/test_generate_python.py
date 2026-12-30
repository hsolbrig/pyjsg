import os
from contextlib import redirect_stdout
from io import BytesIO, TextIOWrapper

import pytest


@pytest.mark.parametrize("flags", [[], ["-e", "-v"]])
def test_generate_defaults_to_stdout(tmp_path, capsys, flags):
    from pyjsg.parser_impl.generate_python import generate

    schema = tmp_path / "document.jsg"
    schema.write_text("Document { title:@string }\n", encoding="utf-8")
    output = tmp_path / "explicit.py"
    assert generate([str(schema), "-nh", "-o", str(output)]) == 0
    assert capsys.readouterr().out == ""

    assert generate([str(schema), "-nh", *flags]) == 0
    result = capsys.readouterr()
    assert result.out == output.read_text(encoding="utf-8")
    assert not schema.with_suffix(".py").exists()
    assert ("Testing generated Python" in result.err) == bool(flags)


def test_stdout_is_utf8(tmp_path):
    from pyjsg.parser_impl.generate_python import generate

    schema = tmp_path / "café.jsg"
    schema.write_text("Document { title:@string }\n", encoding="utf-8")
    output = BytesIO()
    stream = TextIOWrapper(output, encoding="ascii")
    with redirect_stdout(stream):
        assert generate([str(schema)]) == 0
    stream.flush()
    assert schema.name in output.getvalue().decode("utf-8")


def test_invalid_schema_leaves_stdout_empty(tmp_path, capsys):
    from pyjsg.parser_impl.generate_python import generate

    schema = tmp_path / "bad.jsg"
    schema.write_text("Document { title:Missing }\n", encoding="utf-8")

    assert generate([str(schema)]) == 1
    result = capsys.readouterr()
    assert result.out == ""
    assert "Undefined token: Missing" in result.err
    assert "Conversion failed" in result.err
    assert not schema.with_suffix(".py").exists()


def test_execute_item(tmp_path):
    from pyjsg.parser_impl.generate_python import generate, evaluate

    basedir = os.path.abspath(os.path.dirname(__file__))
    goodfile = tmp_path / "goodjsg.py"
    badfile = tmp_path / "badjsg.py"

    # Make sure that a simple generate works
    assert generate([os.path.join(basedir, "jsg", "complexfacet.jsg"), "-o", str(goodfile), "-e", "-nh"]) == 0

    # Make sure that we can detect exceptions and errors
    with open(badfile, 'w') as bf:
        bf.write("i=1/0\n")
        with open(goodfile) as gf:
            bf.write(gf.read())

    with pytest.raises(ZeroDivisionError):
        evaluate("bar", str(badfile), False)

    # Make sure that our namespace hasn't been messed up
    assert 'bar' not in globals()