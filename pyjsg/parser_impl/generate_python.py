import importlib.abc
import importlib.util
import os
import sys
from argparse import ArgumentParser
from contextlib import ExitStack
from tempfile import TemporaryDirectory

try:
    from antlr4 import CommonTokenStream
    from antlr4 import FileStream, InputStream
    from antlr4.error.ErrorListener import ErrorListener
except ImportError as e:
    raise ImportError(
        "The .jsg -> Python compiler requires the antlr runtime, which is an optional"
        " dependency: pip install 'pyjsg[compiler]'") from e
from pyjsg.parser.jsgParser import jsgParser

from pyjsg.parser.jsgLexer import jsgLexer
from pyjsg.parser_impl.jsg_doc_parser import JSGDocParser
from pyjsg.parser_impl.jsg_assign import report
from pyjsg.parser_impl.jsg_schema import JSGSchema, JSGSyntaxError
from pyjsg.parser_impl.parser_utils import JSGUnsupported


class ParseErrorListener(ErrorListener):

    def __init__(self):
        self.n_errors = 0

    def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e):
        self.n_errors += 1


def _write_stdout(python: str) -> None:
    # Redirected Python source needs UTF-8 even on a non-UTF-8 console.
    binary_stdout = getattr(sys.stdout, "buffer", None)
    if binary_stdout is None:
        sys.stdout.write(python)
    else:
        binary_stdout.write(python.encode("utf-8"))


def do_parse(infilename: str, outfilename: str | None, verbose: bool, header: bool) -> bool:
    """
    Parse the JSG file and write the generated Python.
    :param infilename: file containing jsg
    :param outfilename: target Python file, or None for stdout
    :param verbose: verbose output flag
    :param header: output header flag
    :return: true if success
    """
    python = parse(FileStream(infilename, encoding="utf-8"), infilename, emit_header=header, url=infilename)
    if python is None:
        return False
    if outfilename is None:
        _write_stdout(python)
    else:
        with open(outfilename, 'w', encoding='utf-8') as outfile:
            outfile.write(python)
        if verbose:
            print("Output written to {}".format(outfilename))
    return True


def parse(input_: str | FileStream, source: str, emit_header: bool=True, url: str | None = None) -> str | None:
    """Parse the text in infile and save the results in outfile

    :param input_: string or stream to parse
    :param source: source name for python file header
    :param emit_header: True means include header in python file
    :param url: URL or path of the grammar, which .IMPORTs are relative to.  Default: the current directory
    :return: python text if successful
    """

    # Step 1: Tokenize the input stream
    error_listener = ParseErrorListener()
    if not isinstance(input_, FileStream):
        input_ = InputStream(input_)
    lexer = jsgLexer(input_)
    lexer.addErrorListener(error_listener)
    tokens = CommonTokenStream(lexer)
    tokens.fill()
    if error_listener.n_errors:
        return None

    # Step 2: Generate the parse tree
    parser = jsgParser(tokens)
    parser.addErrorListener(error_listener)
    parse_tree = parser.doc()
    if error_listener.n_errors:
        return None

    # Step 3: Transform the results the results
    imports = any(d.importDirective() for d in parse_tree.directive())
    schema = JSGSchema(str(input_), url) if imports else None
    parser = JSGDocParser()
    parser.visitDoc(parse_tree, list(schema.elements.values()) if schema else None)

    if parser.undefined_tokens():
        for literal in ('true', 'false', 'null'):
            if literal in parser.undefined_tokens():
                raise JSGUnsupported(f"the constant {literal}")
        for tkn in parser.undefined_tokens():
            print("Undefined token: " + tkn, file=sys.stderr)
        return None

    python = parser.as_python(source, emit_header=emit_header)
    report(schema or JSGSchema(str(input_), url))
    return python


def genargs() -> ArgumentParser:
    """
    Create a command line parser
    :return: parser
    """
    parser = ArgumentParser()
    parser.add_argument("infile", help="Input JSG specification")
    parser.add_argument("-o", "--outfile", help="Output Python file (default: stdout)")
    parser.add_argument("-e", "--evaluate", help="Evaluate resulting python file as a test", action="store_true")
    parser.add_argument("-v", "--verbose", help="Verbose output", action="store_true")
    parser.add_argument("-nh", "--noheader", help="Omit date and version information from header", action="store_false")
    return parser


def evaluate(module_name: str, fname: str, verbose: bool):
    """
    Load fname as a module.  Will raise an exception if there is an error
    :param module_name: resulting name of module
    :param fname: name to load
    :param verbose: verbose houtput
    """
    if verbose:
        print("Testing {}".format(fname))
    spec = importlib.util.spec_from_file_location(module_name, fname)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)


def generate(argv: list[str] | None = None) -> int:
    opts = genargs().parse_args(argv)
    with ExitStack() as resources:
        outfilename = opts.outfile or None
        evaluate_stdout = opts.evaluate and outfilename is None
        if evaluate_stdout:
            directory = resources.enter_context(TemporaryDirectory())
            outfilename = os.path.join(directory, "generated.py")
        verbose_file = opts.verbose and not evaluate_stdout

        try:
            parsed = do_parse(opts.infile, outfilename, verbose_file, opts.noheader)
        except (JSGSyntaxError, JSGUnsupported, OSError) as e:
            print(e, file=sys.stderr)
            parsed = False
        if not parsed:
            print("Conversion failed", file=sys.stderr)
            return 1

        if opts.evaluate:
            if evaluate_stdout and opts.verbose:
                print("Testing generated Python", file=sys.stderr)
            evaluate("generate_python_namespace", outfilename, verbose_file)
            if evaluate_stdout:
                with open(outfilename, encoding="utf-8") as generated:
                    _write_stdout(generated.read())
        return 0
