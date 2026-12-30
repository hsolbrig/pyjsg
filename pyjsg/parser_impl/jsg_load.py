""" Finds and reads grammars and the grammars that they import, from files or the web """
import os
import re
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, urldefrag, urljoin, urlsplit
from urllib.request import url2pathname, urlopen

Loader = Callable[[str, str | None], tuple[str, str]]      # (reference, URL of the importer) -> (URL, text)

TIMEOUT = 30


def location_to_url(location: str | None) -> str:
    """ The absolute URL of a URL or a path.  Paths are relative to the current directory. """
    location = str(location or '')
    if re.match(r'[a-zA-Z][a-zA-Z0-9+.-]+:', location):         # C: is a drive
        return location
    url = Path(os.path.abspath(location)).as_uri()
    return url if location else url.rstrip('/') + '/'


def _file_path(url: str) -> str:
    if urlsplit(url).netloc not in ('', 'localhost'):
        raise ValueError("file: URLs can't name another computer")
    return url2pathname(urlsplit(url).path)


def resolve_import(ref: str, base: str) -> str:
    """ The absolute URL of an .IMPORT, which is a URL reference, relative to the grammar that it is in """
    url = quote(urldefrag(urljoin(base, ref)).url, safe="%/:?=&~+!$,;'@()*[]")
    scheme = urlsplit(url).scheme
    if scheme not in ('file', 'http', 'https'):
        raise ValueError(f"can't load {url}, imported by {base}: unsupported scheme")
    if scheme == 'file':
        if urlsplit(base).scheme != 'file':
            raise ValueError(f"can't load {url}, imported by {base}: grammars from the web can't import local files")
        url = Path(_file_path(url)).as_uri()        # one spelling for each file
    return url


def read_url(url: str) -> tuple[str, str]:
    """ Return where the text turned out to be, as redirects change what relative references are relative to, and the text """
    scheme = urlsplit(url).scheme
    if scheme == 'file':
        return url, Path(_file_path(url)).read_text(encoding='utf-8')
    if scheme not in ('http', 'https'):
        raise ValueError("unsupported scheme")
    with urlopen(url, timeout=TIMEOUT) as response:
        return response.geturl(), response.read().decode('utf-8')


def load(ref: str, base: str | None) -> tuple[str, str]:
    """ The usual Loader.  Without a base, ref is a path or URL; with one, it is an .IMPORT """
    url = resolve_import(ref, base) if base else location_to_url(ref)
    try:
        return read_url(url)
    except (OSError, ValueError) as e:
        raise OSError(f"can't load {url}{f', imported by {base}' if base else ''}: {e}") from e
