"""Loopback HTTP API for the synthetic demo."""

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .workflow import (
    InvalidRequest,
    ProcureFlow,
    RequestConflict,
    RequestNotFound,
    UnauthorizedDecision,
)


MAX_BODY_BYTES = 16 * 1024


def build_server(workflow: ProcureFlow, port: int = 8000) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _parts(self) -> list[str]:
            return urlsplit(self.path).path.removeprefix("/").split("/")

        def _send(self, status: HTTPStatus, payload: object) -> None:
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status: HTTPStatus, detail: str) -> None:
            self._send(status, {"error": detail})

        def _get_body(self) -> dict:
            if self.headers.get_content_type() != "application/json":
                raise InvalidRequest("Content-Type must be application/json")
            try:
                size = int(self.headers.get("Content-Length", ""))
            except ValueError as error:
                raise InvalidRequest("A valid Content-Length is required") from error
            if not 0 < size <= MAX_BODY_BYTES:
                raise InvalidRequest(f"The JSON body must be 1 to {MAX_BODY_BYTES} bytes")

            try:
                body = json.loads(self.rfile.read(size).decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as error:
                raise InvalidRequest("The request body must contain valid JSON") from error
            if not isinstance(body, dict):
                raise InvalidRequest("The request body must be a JSON object")
            return body

        def do_GET(self) -> None:
            try:
                match self._parts():
                    case ["health"]:
                        self._send(HTTPStatus.OK, {"status": "ok", "mode": "synthetic-demo"})
                    case ["requests"]:
                        self._send(HTTPStatus.OK, workflow.list_requests())
                    case ["requests", request_id] if request_id:
                        self._send(HTTPStatus.OK, workflow.get(request_id))
                    case _:
                        self._error(HTTPStatus.NOT_FOUND, "Route not found")
            except RequestNotFound as error:
                self._error(HTTPStatus.NOT_FOUND, str(error))
            except InvalidRequest as error:
                self._error(HTTPStatus.BAD_REQUEST, str(error))

        def do_POST(self) -> None:
            try:
                match self._parts():
                    case ["requests"]:
                        self._send(HTTPStatus.OK, workflow.submit(self._get_body()))
                    case ["requests", request_id, "decision"] if request_id:
                        body = self._get_body()
                        if body.keys() != {"actor", "approved"}:
                            raise InvalidRequest("A decision requires actor and approved")
                        self._send(HTTPStatus.OK, workflow.decide(request_id, **body))
                    case _:
                        self._error(HTTPStatus.NOT_FOUND, "Route not found")
            except InvalidRequest as error:
                self._error(HTTPStatus.BAD_REQUEST, str(error))
            except RequestNotFound as error:
                self._error(HTTPStatus.NOT_FOUND, str(error))
            except UnauthorizedDecision as error:
                self._error(HTTPStatus.FORBIDDEN, str(error))
            except RequestConflict as error:
                self._error(HTTPStatus.CONFLICT, str(error))

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
