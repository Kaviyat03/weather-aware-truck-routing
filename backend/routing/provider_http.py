import gzip
import json
from functools import partial
from http.client import HTTPSConnection
from urllib.request import HTTPSHandler, Request, build_opener


class _ProviderConnection(HTTPSConnection):
    def __init__(self, host, *, read_timeout, **kwargs):
        super().__init__(host, **kwargs)
        self._read_timeout = read_timeout

    def connect(self):
        try:
            super().connect()
        except OSError as error:
            error.provider_phase = 'connect'
            raise
        self.sock.settimeout(self._read_timeout)


class _ProviderHTTPSHandler(HTTPSHandler):
    def __init__(self, context, read_timeout):
        super().__init__(context=context)
        self._connection = partial(_ProviderConnection, read_timeout=read_timeout)

    def https_open(self, request):
        return self.do_open(self._connection, request, context=self._context)


def open_https(url, *, connect_timeout, read_timeout, context):
    opener = build_opener(_ProviderHTTPSHandler(context, read_timeout))
    request = Request(url, headers={'Accept-Encoding': 'gzip'})
    return opener.open(request, timeout=connect_timeout)


def read_payload(response, limit=-1):
    headers = getattr(response, 'headers', None) or {}
    if headers.get('Content-Encoding', '').lower() == 'gzip':
        with gzip.GzipFile(fileobj=response) as decoded:
            return decoded.read(limit)
    return response.read(limit)


def read_json(response):
    return json.loads(read_payload(response))
