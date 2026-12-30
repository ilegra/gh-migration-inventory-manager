"""Loopback HTTP server implementing the supported GitHub fake API."""

from __future__ import annotations

import http.server
import json
import re
import threading
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Protocol
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .github_state import GitHubFakeState

_ROUTES = (
    "GET /orgs/{org}/repos",
    "GET /repos/{owner}/{repo}/actions/workflows",
    "GET /orgs/{org}/teams",
    "GET /orgs/{org}/teams/{team_slug}/repos",
    "GET /repos/{owner}/{repo}/rulesets",
    "GET /repos/{owner}/{repo}/collaborators",
    "POST /orgs/{org}/repos",
    "PUT /orgs/{org}/teams/{team_slug}/repos/{owner}/{repo}",
    "DELETE /orgs/{org}/teams/{team_slug}/repos/{owner}/{repo}",
)
_ERROR_MESSAGES = {
    400: "Invalid request",
    401: "Requires authentication",
    403: "Resource not accessible",
    404: "Not Found",
    422: "Validation Failed",
}
_MAX_BODY_BYTES = 1_048_576


class _MalformedRequest(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ScenarioConfig:
    """Per-server HTTP status overrides keyed by method and route template."""

    status_overrides: Mapping[str, int] | None = None

    def __post_init__(self) -> None:
        supplied = {} if self.status_overrides is None else dict(self.status_overrides)
        unknown = set(supplied) - set(_ROUTES)
        if unknown:
            raise ValueError(f"Unknown GitHub fake route overrides: {sorted(unknown)}")
        for route, status in supplied.items():
            if type(status) is not int or status < 200 or status > 599:
                raise ValueError(f"Invalid HTTP status override for {route}")
        object.__setattr__(self, "status_overrides", MappingProxyType(supplied))

    def status_for(self, route: str) -> int | None:
        """Return the override for a route, if one was configured."""
        assert self.status_overrides is not None
        return self.status_overrides.get(route)


@dataclass(frozen=True, slots=True)
class RequestObservation:
    """Safe request summary; deliberately excludes headers, bodies, and queries."""

    method: str
    route: str | None
    status: int
    page: int | None = None
    per_page: int | None = None


@dataclass(frozen=True, slots=True)
class _Response:
    status: int
    body: bytes
    route: str | None
    headers: Mapping[str, str]
    page: int | None = None
    per_page: int | None = None


class _LoopbackHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class GitHubFakeServer:
    """Serve deterministic GitHub-shaped resources from isolated in-memory state.

    Start the server explicitly with :meth:`start`, then use :attr:`base_url`.
    The server binds only to loopback and can be safely stopped more than once.
    """

    def __init__(
        self,
        *,
        seed: Mapping[str, object] | None = None,
        scenario: ScenarioConfig | None = None,
    ) -> None:
        """Create an independent server definition without opening a socket."""
        seeded_state = GitHubFakeState.load()
        resources: dict[str, object] = {
            resource: seeded_state.read(resource)
            for resource in GitHubFakeState.RESOURCES
        }
        if seed is not None:
            unknown = set(seed) - set(GitHubFakeState.RESOURCES)
            if unknown:
                raise ValueError(
                    f"Unknown GitHub fake seed resources: {sorted(unknown)}"
                )
            for resource, records in seed.items():
                resources[resource] = deepcopy(records)
        self._state = GitHubFakeState(resources)
        self._scenario = ScenarioConfig() if scenario is None else scenario
        self._httpd: _LoopbackHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._base_url: str | None = None
        self._observations: list[RequestObservation] = []
        self._request_lock = threading.Lock()

    @property
    def base_url(self) -> str:
        """Return the local server URL after it has started."""
        if self._base_url is None:
            raise RuntimeError("GitHub fake server has not been started")
        return self._base_url

    @property
    def observations(self) -> tuple[RequestObservation, ...]:
        """Return an immutable snapshot of sanitized request observations."""
        with self._request_lock:
            return tuple(self._observations)

    def start(self) -> GitHubFakeServer:
        """Bind an ephemeral loopback port and start serving requests."""
        if self._httpd is not None:
            raise RuntimeError("GitHub fake server is already started")

        handler = self._make_handler()
        server = _LoopbackHTTPServer(("127.0.0.1", 0), handler, bind_and_activate=False)
        self._httpd = server
        try:
            server.server_bind()
            server.server_activate()
            address = server.server_address
            port = int(address[1])
            self._base_url = f"http://127.0.0.1:{port}"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            self._thread = thread
            thread.start()
        except BaseException:
            self._close_resources()
            raise
        return self

    def stop(self) -> None:
        """Stop the serving thread, join it, and close its listening socket."""
        self._close_resources()

    def __enter__(self) -> GitHubFakeServer:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        del exc_info
        self.stop()

    def _close_resources(self) -> None:
        server, thread = self._httpd, self._thread
        if server is not None:
            if thread is not None and thread.is_alive():
                server.shutdown()
            server.server_close()
        if thread is not None and thread.ident is not None:
            thread.join()
        self._httpd = None
        self._thread = None
        self._base_url = None

    def _make_handler(self) -> type[http.server.BaseHTTPRequestHandler]:
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                self._serve("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._serve("POST")

            def do_PUT(self) -> None:  # noqa: N802
                self._serve("PUT")

            def do_DELETE(self) -> None:  # noqa: N802
                self._serve("DELETE")

            def log_message(self, format: str, *args: object) -> None:
                del format, args

            def _serve(self, method: str) -> None:
                request_body, body_error = self._read_body()
                if body_error is not None:
                    route, _ = owner._match_route(method, urlsplit(self.path).path)
                    response = owner._error_response(body_error, route)
                else:
                    response = owner._dispatch(method, self.path, request_body)
                owner._record(method, response)
                self.send_response(response.status)
                for name, value in response.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(response.body)))
                self.end_headers()
                if response.body:
                    self.wfile.write(response.body)

            def _read_body(self) -> tuple[bytes, int | None]:
                if self.command not in {"POST", "PUT"}:
                    return b"", None
                raw_length = self.headers.get("Content-Length", "0")
                try:
                    length = int(raw_length)
                except ValueError:
                    return b"", 400
                if length < 0 or length > _MAX_BODY_BYTES:
                    self.close_connection = True
                    return b"", 400
                body = self.rfile.read(length)
                if len(body) != length:
                    return b"", 400
                return body, None

        return Handler

    def _dispatch(self, method: str, raw_target: str, body: bytes) -> _Response:
        parsed = urlsplit(raw_target)
        path = parsed.path
        route, values = self._match_route(method, path)
        if route is None:
            return self._error_response(404, None)

        page: int | None = None
        per_page: int | None = None
        if method == "GET":
            try:
                page, per_page = self._pagination(parsed.query)
            except ValueError:
                return self._error_response(400, route)

        override = self._scenario.status_for(route)
        if override is not None and not 200 <= override < 300:
            return self._error_response(override, route, page, per_page)

        with self._request_lock:
            try:
                if method == "GET":
                    records, total_count, is_workflows = self._read_route(route, values)
                    assert page is not None and per_page is not None
                    start = (page - 1) * per_page
                    selected = records[start : start + per_page]
                    payload: object
                    if is_workflows:
                        payload = {"total_count": total_count, "workflows": selected}
                    else:
                        payload = selected
                    return self._json_response(
                        200 if override is None else override,
                        payload,
                        route,
                        page,
                        per_page,
                        total_count,
                        values,
                    )
                if method == "POST":
                    return self._create_repository(route, values, body, override)
                return self._change_team_grant(route, values, method, body, override)
            except LookupError:
                return self._error_response(404, route, page, per_page)
            except _MalformedRequest:
                return self._error_response(400, route, page, per_page)
            except (TypeError, ValueError, KeyError):
                return self._error_response(422, route, page, per_page)

    def _read_route(
        self, route: str, values: Mapping[str, str]
    ) -> tuple[list[dict[str, Any]], int, bool]:
        if route == "GET /orgs/{org}/repos":
            organization = values["org"]
            if not self._organization_exists(organization):
                raise LookupError
            records = self._state.read("repositories", owner=organization)
        elif route == "GET /repos/{owner}/{repo}/actions/workflows":
            repository = self._require_repository(values["owner"], values["repo"])
            records = self._state.read("workflows", repository=repository)
            return records, len(records), True
        elif route == "GET /orgs/{org}/teams":
            organization = values["org"]
            if not self._organization_exists(organization):
                raise LookupError
            records = self._teams_for(organization)
        elif route == "GET /orgs/{org}/teams/{team_slug}/repos":
            organization = values["org"]
            team_slug = values["team_slug"]
            grants = self._grants_for(organization, team_slug)
            if not grants:
                raise LookupError
            records = []
            for grant in grants:
                repo_data = self._repository_by_full_name(grant["repository"])
                if repo_data is None:
                    continue
                record = deepcopy(repo_data)
                record["permission"] = grant["permission"]
                record["permissions"] = self._permission_flags(grant["permission"])
                records.append(record)
        elif route == "GET /repos/{owner}/{repo}/rulesets":
            repository = self._require_repository(values["owner"], values["repo"])
            records = self._state.read("rulesets", repository=repository)
        else:
            repository = self._require_repository(values["owner"], values["repo"])
            records = self._state.read("collaborators", repository=repository)
        return records, len(records), False

    def _create_repository(
        self,
        route: str,
        values: Mapping[str, str],
        body: bytes,
        override: int | None,
    ) -> _Response:
        organization = values["org"]
        if not self._organization_exists(organization):
            return self._error_response(404, route)
        payload = self._decode_object(body)
        name = payload.get("name")
        private = payload.get("private", False)
        default_branch = payload.get("default_branch", "main")
        if (
            not isinstance(name, str)
            or not name.strip()
            or "/" in name
            or type(private) is not bool
            or not isinstance(default_branch, str)
            or not default_branch.strip()
        ):
            return self._error_response(400, route)
        full_name = f"{organization}/{name}"
        if self._repository_by_full_name(full_name) is not None:
            return self._error_response(422, route)
        identifiers = [record["id"] for record in self._state.read("repositories")]
        record = {
            "id": max(identifiers, default=1000) + 1,
            "name": name,
            "full_name": full_name,
            "owner": organization,
            "private": private,
            "archived": False,
            "default_branch": default_branch,
            "html_url": f"https://github.invalid/{quote(organization)}/{quote(name)}",
        }
        created = self._state.mutate("repositories", "create", record)
        return self._json_response(
            201 if override is None else override, created, route
        )

    def _change_team_grant(
        self,
        route: str,
        values: Mapping[str, str],
        method: str,
        body: bytes,
        override: int | None,
    ) -> _Response:
        organization = values["org"]
        team_slug = values["team_slug"]
        if values["owner"] != organization:
            raise LookupError
        repository = self._require_repository(values["owner"], values["repo"])
        grants = self._grants_for(organization, team_slug)
        if not grants:
            raise LookupError
        existing = next(
            (grant for grant in grants if grant["repository"] == repository),
            None,
        )
        if method == "DELETE":
            if existing is None:
                raise LookupError
            self._state.mutate("team_grants", "delete", {"id": existing["id"]})
        else:
            payload = self._decode_object(body)
            permission = payload.get("permission", "write")
            if not isinstance(permission, str) or permission not in {
                "pull",
                "triage",
                "push",
                "maintain",
                "admin",
            }:
                return self._error_response(400, route)
            grant = {
                "id": (
                    existing["id"]
                    if existing is not None
                    else max(
                        (item["id"] for item in self._state.read("team_grants")),
                        default=3000,
                    )
                    + 1
                ),
                "team": team_slug,
                "repository": repository,
                "permission": permission,
            }
            self._state.mutate(
                "team_grants",
                "update" if existing is not None else "create",
                grant,
            )
        return _Response(
            204 if override is None else override,
            b"",
            route,
            MappingProxyType({}),
        )

    @staticmethod
    def _decode_object(body: bytes) -> dict[str, Any]:
        if not body:
            return {}
        try:
            decoded = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise _MalformedRequest("Request body must be valid JSON") from error
        if not isinstance(decoded, dict):
            raise _MalformedRequest("Request body must be a JSON object")
        return decoded

    def _organization_exists(self, organization: str) -> bool:
        return any(
            repo["owner"] == organization for repo in self._state.read("repositories")
        )

    def _repository_by_full_name(self, full_name: str) -> dict[str, Any] | None:
        matches = self._state.read("repositories", full_name=full_name)
        return matches[0] if matches else None

    def _require_repository(self, owner: str, repository: str) -> str:
        full_name = f"{owner}/{repository}"
        if self._repository_by_full_name(full_name) is None:
            raise LookupError
        return full_name

    def _grants_for(self, organization: str, team_slug: str) -> list[dict[str, Any]]:
        return [
            grant
            for grant in self._state.read("team_grants", team=team_slug)
            if grant["repository"].split("/", 1)[0] == organization
        ]

    def _teams_for(self, organization: str) -> list[dict[str, Any]]:
        teams: dict[str, dict[str, Any]] = {}
        for grant in self._state.read("team_grants"):
            if grant["repository"].split("/", 1)[0] != organization:
                continue
            teams.setdefault(
                grant["team"],
                {
                    "id": grant["id"],
                    "name": grant["team"],
                    "slug": grant["team"],
                    "organization": {"login": organization},
                },
            )
        return list(teams.values())

    @staticmethod
    def _permission_flags(permission: str) -> dict[str, bool]:
        levels = ("pull", "triage", "push", "maintain", "admin")
        permission = {"read": "pull", "write": "push"}.get(permission, permission)
        granted = levels.index(permission) if permission in levels else 0
        return {level: index <= granted for index, level in enumerate(levels)}

    @staticmethod
    def _pagination(query: str) -> tuple[int, int]:
        try:
            parameters = parse_qs(query, keep_blank_values=True, max_num_fields=32)
        except ValueError as error:
            raise ValueError("Malformed pagination query") from error
        page_values = parameters.get("page", ["1"])
        per_page_values = parameters.get("per_page", ["30"])
        if len(page_values) != 1 or len(per_page_values) != 1:
            raise ValueError("Pagination parameters must be unique")
        page, per_page = int(page_values[0]), int(per_page_values[0])
        if page < 1 or per_page < 1 or per_page > 100:
            raise ValueError("Pagination parameters are out of range")
        return page, per_page

    def _json_response(
        self,
        status: int,
        payload: object,
        route: str,
        page: int | None = None,
        per_page: int | None = None,
        total_count: int | None = None,
        route_values: Mapping[str, str] | None = None,
    ) -> _Response:
        encoded = (
            b""
            if status == 204
            else json.dumps(payload, allow_nan=False).encode("utf-8")
        )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if (
            page is not None
            and per_page is not None
            and total_count is not None
            and route_values is not None
        ):
            links = self._pagination_links(
                route, route_values, page, per_page, total_count
            )
            if links:
                headers["Link"] = ", ".join(links)
        return _Response(
            status,
            encoded,
            route,
            MappingProxyType(headers),
            page,
            per_page,
        )

    def _pagination_links(
        self,
        route: str,
        route_values: Mapping[str, str],
        page: int,
        per_page: int,
        total_count: int,
    ) -> list[str]:
        last_page = max(1, (total_count + per_page - 1) // per_page)
        relations: list[tuple[str, int]] = []
        if page > 1:
            relations.append(("first", 1))
            relations.append(("prev", page - 1))
        if page < last_page:
            relations.append(("next", page + 1))
            relations.append(("last", last_page))
        path = self._canonical_path(route, route_values)
        return [
            f'<{self.base_url}{path}?page={link_page}&per_page={per_page}>; rel="{relation}"'
            for relation, link_page in relations
        ]

    @staticmethod
    def _canonical_path(route: str, values: Mapping[str, str]) -> str:
        path = route.split(" ", 1)[1]
        for key, value in values.items():
            path = path.replace("{" + key + "}", quote(value, safe=""))
        return path

    def _error_response(
        self,
        status: int,
        route: str | None,
        page: int | None = None,
        per_page: int | None = None,
    ) -> _Response:
        message = _ERROR_MESSAGES.get(status, "Internal Server Error")
        encoded = json.dumps({"message": message}).encode("utf-8")
        return _Response(
            status,
            encoded,
            route,
            MappingProxyType({"Content-Type": "application/json"}),
            page,
            per_page,
        )

    def _record(self, method: str, response: _Response) -> None:
        with self._request_lock:
            self._observations.append(
                RequestObservation(
                    method,
                    response.route,
                    response.status,
                    response.page,
                    response.per_page,
                )
            )

    @staticmethod
    def _match_route(method: str, path: str) -> tuple[str | None, dict[str, str]]:
        patterns = (
            (
                "GET /orgs/{org}/repos",
                re.compile(r"/orgs/([^/]+)/repos"),
                ("org",),
            ),
            (
                "GET /repos/{owner}/{repo}/actions/workflows",
                re.compile(r"/repos/([^/]+)/([^/]+)/actions/workflows"),
                ("owner", "repo"),
            ),
            (
                "GET /orgs/{org}/teams",
                re.compile(r"/orgs/([^/]+)/teams"),
                ("org",),
            ),
            (
                "GET /orgs/{org}/teams/{team_slug}/repos",
                re.compile(r"/orgs/([^/]+)/teams/([^/]+)/repos"),
                ("org", "team_slug"),
            ),
            (
                "GET /repos/{owner}/{repo}/rulesets",
                re.compile(r"/repos/([^/]+)/([^/]+)/rulesets"),
                ("owner", "repo"),
            ),
            (
                "GET /repos/{owner}/{repo}/collaborators",
                re.compile(r"/repos/([^/]+)/([^/]+)/collaborators"),
                ("owner", "repo"),
            ),
            (
                "POST /orgs/{org}/repos",
                re.compile(r"/orgs/([^/]+)/repos"),
                ("org",),
            ),
            (
                "PUT /orgs/{org}/teams/{team_slug}/repos/{owner}/{repo}",
                re.compile(r"/orgs/([^/]+)/teams/([^/]+)/repos/([^/]+)/([^/]+)"),
                ("org", "team_slug", "owner", "repo"),
            ),
            (
                "DELETE /orgs/{org}/teams/{team_slug}/repos/{owner}/{repo}",
                re.compile(r"/orgs/([^/]+)/teams/([^/]+)/repos/([^/]+)/([^/]+)"),
                ("org", "team_slug", "owner", "repo"),
            ),
        )
        for template, pattern, names in patterns:
            if template.startswith(f"{method} "):
                match = pattern.fullmatch(path)
                if match is not None:
                    return template, {
                        name: unquote(value)
                        for name, value in zip(names, match.groups(), strict=True)
                    }
        return None, {}


class GitHubFakeFactory(Protocol):
    """Create and start an isolated GitHub fake server for a test."""

    def __call__(
        self,
        *,
        seed: Mapping[str, object] | None = None,
        scenario: ScenarioConfig | None = None,
    ) -> GitHubFakeServer: ...
