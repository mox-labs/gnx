"""A service with a bug in it, for the API fuzzing example to find: it divides by zero."""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

NUMBER = {"in": "query", "required": True, "schema": {"type": "integer"}}
OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "division", "version": "1"},
    "paths": {
        "/divide": {
            "get": {
                "parameters": [{"name": "a", **NUMBER}, {"name": "b", **NUMBER}],
                "responses": {
                    "200": {"description": "a / b"},
                    "400": {"description": "a or b is no integer"},
                },
            }
        }
    },
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        asked = urlsplit(self.path)
        if asked.path == "/openapi.json":
            return self._answer(200, OPENAPI)
        if asked.path != "/divide":
            return self._answer(404, "no such path")
        query = parse_qs(asked.query)
        try:
            a, b = int(query["a"][0]), int(query["b"][0])
        except (KeyError, ValueError):
            return self._answer(400, "a and b are integers")
        try:
            return self._answer(200, a / b)
        except ArithmeticError as error:  # the bug: nobody thought of b = 0
            return self._answer(500, str(error))

    def _answer(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        return None


HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
