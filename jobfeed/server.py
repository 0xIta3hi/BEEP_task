"""Lightweight stdlib HTTP server exposing GET /jobs search endpoint."""
import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from jobfeed.feed import DEFAULT_DATA_PATH, _sanitize_text, dedupe, load, search

MAX_QUERY_LENGTH = 100
MAX_QUERY_STRING_LENGTH = 1024
_TRUE_VALUES = {"true", "1", "yes"}
_FALSE_VALUES = {"false", "0", "no"}


class BadRequestError(ValueError):
    """Raised when incoming HTTP query parameters are invalid or malformed."""


def _parse_single_param(params, name):
    values = params.get(name)
    if not values:
        return None
    if len(values) > 1:
        raise BadRequestError(f"Duplicate query parameter: '{name}'.")
    raw = values[0]
    if len(raw) > MAX_QUERY_LENGTH:
        raise BadRequestError(
            f"Query parameter '{name}' exceeds maximum length of {MAX_QUERY_LENGTH} characters."
        )
    return raw


def _parse_bool_param(raw):
    if raw is None:
        return True
    cleaned = _sanitize_text(raw).lower()
    if cleaned in _TRUE_VALUES:
        return True
    if cleaned in _FALSE_VALUES:
        return False
    raise BadRequestError("Invalid boolean value for 'fresher_only'. Expected true, false, 1, or 0.")


def parse_jobs_query(query_string):
    """Parse and validate query parameters for GET /jobs."""
    if len(query_string) > MAX_QUERY_STRING_LENGTH:
        raise BadRequestError("Query string exceeds maximum allowed length.")

    params = parse_qs(query_string, keep_blank_values=True, max_num_fields=20)
    raw_city = _parse_single_param(params, "city")
    raw_q = _parse_single_param(params, "q")
    raw_fresher = _parse_single_param(params, "fresher_only")

    city = _sanitize_text(raw_city) or None if raw_city is not None else None
    role_contains = _sanitize_text(raw_q) or None if raw_q is not None else None
    fresher_only = _parse_bool_param(raw_fresher)
    return city, role_contains, fresher_only


def handle_request(method, target, data_path=None):
    """Handle an HTTP request and return (status_code, headers, json_payload)."""
    parsed = urlsplit(target)
    if parsed.path != "/jobs":
        return HTTPStatus.NOT_FOUND, {}, {"error": "Not found."}

    if method != "GET":
        return HTTPStatus.METHOD_NOT_ALLOWED, {"Allow": "GET"}, {"error": "Method not allowed."}

    try:
        city, role_contains, fresher_only = parse_jobs_query(parsed.query)
    except (BadRequestError, ValueError) as exc:
        return HTTPStatus.BAD_REQUEST, {}, {"error": str(exc)}

    resolved_path = DEFAULT_DATA_PATH if data_path is None else Path(data_path).resolve()
    try:
        jobs = load(resolved_path)
        if not isinstance(jobs, list):
            raise ValueError("Jobs data must be a JSON array.")
        results = search(
            dedupe(jobs),
            city=city,
            role_contains=role_contains,
            fresher_only=fresher_only,
        )
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        return HTTPStatus.INTERNAL_SERVER_ERROR, {}, {"error": "Job data is currently unavailable."}

    return HTTPStatus.OK, {}, results


def make_handler(data_path=None):
    """Create a BaseHTTPRequestHandler bound to a fixed data file path."""
    resolved_data_path = DEFAULT_DATA_PATH if data_path is None else Path(data_path).resolve()

    class JobsRequestHandler(BaseHTTPRequestHandler):
        def _send_json(self, status, extra_headers, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(int(status))
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for k, v in extra_headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _dispatch(self, method):
            try:
                status, headers, payload = handle_request(method, self.path, data_path=resolved_data_path)
            except Exception:
                status, headers, payload = (
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {},
                    {"error": "Internal server error."},
                )
            self._send_json(status, headers, payload)

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def do_PATCH(self):
            self._dispatch("PATCH")

        def log_message(self, format, *args):
            return

    return JobsRequestHandler


def create_server(host="127.0.0.1", port=8000, data_path=None):
    """Instantiate a ThreadingHTTPServer serving GET /jobs."""
    return ThreadingHTTPServer((host, port), make_handler(data_path=data_path))


def main():
    parser = argparse.ArgumentParser(description="Run the jobfeed HTTP server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port)
    print(f"Serving jobfeed on http://{args.host}:{args.port}/jobs")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
