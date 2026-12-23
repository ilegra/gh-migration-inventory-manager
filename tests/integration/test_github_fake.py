"""Contract tests for the reusable loopback GitHub fake."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from fakes.github_server import GitHubFakeFactory, GitHubFakeServer, ScenarioConfig


def _request(
    base_url: str,
    path: str,
    method: str = "GET",
    payload: object | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    request_headers = {} if headers is None else dict(headers)
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}{path}",
        data=body,
        headers=request_headers,
        method=method,
    )
    try:
        response = urllib.request.urlopen(request, timeout=3)
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers.items()), error.read()
    with response:
        return response.status, dict(response.headers.items()), response.read()


def _json(body: bytes) -> Any:
    return json.loads(body)


class TestGitHubFakeServer:
    def test_given_seeded_resources_when_reading_all_routes_then_returns_scoped_github_data(
        self, github_fake_factory: GitHubFakeFactory
    ) -> None:
        server = github_fake_factory()

        status, _, repositories = _request(server.base_url, "/orgs/sample-org/repos")
        assert status == 200
        assert [item["name"] for item in _json(repositories)] == [
            "payments-api",
            "web-portal",
        ]
        assert _request(server.base_url, "/orgs/other-org/repos")[0] == 404

        status, _, workflows = _request(
            server.base_url,
            "/repos/sample-org/payments-api/actions/workflows",
        )
        assert status == 200
        assert _json(workflows) == {
            "total_count": 1,
            "workflows": [
                {
                    "id": 2001,
                    "repository": "sample-org/payments-api",
                    "name": "Build and test",
                    "path": ".github/workflows/build.yml",
                    "state": "active",
                }
            ],
        }

        status, _, teams = _request(server.base_url, "/orgs/sample-org/teams")
        assert status == 200
        assert {team["slug"] for team in _json(teams)} == {"platform", "frontend"}

        status, _, grants = _request(
            server.base_url,
            "/orgs/sample-org/teams/platform/repos",
        )
        assert status == 200
        assert _json(grants)[0]["permission"] == "maintain"
        assert (
            _request(
                server.base_url,
                "/orgs/other-org/teams/platform/repos",
            )[0]
            == 404
        )

        status, _, rulesets = _request(
            server.base_url,
            "/repos/sample-org/payments-api/rulesets",
        )
        assert status == 200
        assert _json(rulesets)[0]["name"] == "Protect main"

        status, _, collaborators = _request(
            server.base_url,
            "/repos/sample-org/payments-api/collaborators",
        )
        assert status == 200
        assert _json(collaborators)[0]["login"] == "synthetic-maintainer"
        assert (
            _request(
                server.base_url,
                "/repos/other-org/payments-api/rulesets",
            )[0]
            == 404
        )

    def test_given_page_size_when_listing_repositories_then_returns_stable_links_and_safe_observations(
        self, github_fake_factory: GitHubFakeFactory
    ) -> None:
        server = github_fake_factory()
        status, headers, first_page = _request(
            server.base_url,
            "/orgs/sample-org/repos?page=1&per_page=1&tracking=private-value",
            headers={"Authorization": "test-auth-header"},
        )
        assert status == 200
        assert _json(first_page)[0]["name"] == "payments-api"
        assert 'rel="next"' in headers["Link"]
        assert 'rel="last"' in headers["Link"]
        next_url = headers["Link"].split(", ")[0].split("<", 1)[1].split(">", 1)[0]
        status, _, second_page = _request(
            server.base_url,
            next_url.removeprefix(server.base_url),
        )
        assert status == 200
        assert _json(second_page)[0]["name"] == "web-portal"
        assert server.observations[0].page == 1
        assert server.observations[0].per_page == 1
        serialized_observations = repr(server.observations)
        assert "test-auth-header" not in serialized_observations
        assert "private-value" not in serialized_observations
        assert "Authorization" not in serialized_observations

        assert (
            _request(
                server.base_url,
                "/orgs/sample-org/repos?page=0&per_page=1",
            )[0]
            == 400
        )
        assert (
            _request(
                server.base_url,
                "/orgs/sample-org/repos?page=1&page=2",
            )[0]
            == 400
        )

    def test_given_instance_status_overrides_when_requests_are_made_then_scenarios_remain_isolated(
        self, github_fake_factory: GitHubFakeFactory
    ) -> None:
        mutable_overrides = {"GET /orgs/{org}/repos": 401}
        scenario = ScenarioConfig(mutable_overrides)
        mutable_overrides["GET /orgs/{org}/repos"] = 200
        restricted = github_fake_factory(scenario=scenario)
        denied = github_fake_factory(
            scenario=ScenarioConfig(
                {
                    "GET /orgs/{org}/teams": 403,
                    "GET /repos/{owner}/{repo}/rulesets": 404,
                }
            )
        )
        successful = github_fake_factory()

        status, _, error_body = _request(restricted.base_url, "/orgs/sample-org/repos")
        assert status == 401
        assert _json(error_body) == {"message": "Requires authentication"}
        assert _request(denied.base_url, "/orgs/sample-org/teams")[0] == 403
        assert (
            _request(
                denied.base_url,
                "/repos/sample-org/payments-api/rulesets",
            )[0]
            == 404
        )
        assert _request(successful.base_url, "/orgs/sample-org/repos")[0] == 200
        assert _request(denied.base_url, "/orgs/sample-org/repos")[0] == 200

        with pytest.raises(ValueError):
            ScenarioConfig({"GET /unknown": 401})
        with pytest.raises(ValueError):
            ScenarioConfig({"GET /orgs/{org}/repos": 99})

    def test_given_valid_writes_when_reading_resources_then_successful_changes_are_visible(
        self, github_fake_factory: GitHubFakeFactory
    ) -> None:
        server = github_fake_factory()
        status, _, created_body = _request(
            server.base_url,
            "/orgs/sample-org/repos",
            method="POST",
            payload={"name": "new-service", "private": True},
        )
        assert status == 201
        created = _json(created_body)
        assert created["full_name"] == "sample-org/new-service"
        assert created["default_branch"] == "main"
        assert any(
            repo["name"] == "new-service"
            for repo in _json(_request(server.base_url, "/orgs/sample-org/repos")[2])
        )

        grant_path = "/orgs/sample-org/teams/platform/repos/sample-org/new-service"
        assert (
            _request(
                server.base_url,
                grant_path,
                method="PUT",
                payload={"permission": "maintain"},
            )[0]
            == 204
        )
        _, _, team_repositories = _request(
            server.base_url,
            "/orgs/sample-org/teams/platform/repos",
        )
        new_grant = next(
            repo for repo in _json(team_repositories) if repo["name"] == "new-service"
        )
        assert new_grant["permission"] == "maintain"
        assert new_grant["permissions"]["maintain"] is True

        assert (
            _request(
                server.base_url,
                grant_path,
                method="DELETE",
            )[0]
            == 204
        )
        _, _, team_repositories = _request(
            server.base_url,
            "/orgs/sample-org/teams/platform/repos",
        )
        assert all(repo["name"] != "new-service" for repo in _json(team_repositories))

    def test_given_malformed_or_rejected_writes_when_submitted_then_state_is_unchanged(
        self, github_fake_factory: GitHubFakeFactory
    ) -> None:
        server = github_fake_factory(
            scenario=ScenarioConfig({"POST /orgs/{org}/repos": 403})
        )
        initial_repositories = _json(
            _request(server.base_url, "/orgs/sample-org/repos")[2]
        )
        assert (
            _request(
                server.base_url,
                "/orgs/sample-org/repos",
                method="POST",
                payload={"name": "forbidden"},
            )[0]
            == 403
        )
        assert (
            _json(_request(server.base_url, "/orgs/sample-org/repos")[2])
            == initial_repositories
        )

        successful = github_fake_factory()
        assert (
            _request(
                successful.base_url,
                "/orgs/sample-org/repos",
                method="POST",
                payload={"name": "broken"},
                headers={"Content-Type": "application/json"},
            )[0]
            == 201
        )
        # A non-object JSON body is rejected before any resource is changed.
        bad_request = urllib.request.Request(
            f"{successful.base_url}/orgs/sample-org/repos",
            data=b"[]",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(bad_request, timeout=3)
        assert error.value.code == 400
        assert (
            len(_json(_request(successful.base_url, "/orgs/sample-org/repos")[2])) == 3
        )

        bad_grant = urllib.request.Request(
            f"{successful.base_url}/orgs/sample-org/teams/platform/repos/"
            "sample-org/payments-api",
            data=b"{bad json",
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(bad_grant, timeout=3)
        assert error.value.code == 400
        _, _, grants = _request(
            successful.base_url,
            "/orgs/sample-org/teams/platform/repos",
        )
        assert len(_json(grants)) == 1
        assert (
            _request(
                successful.base_url,
                "/orgs/sample-org/teams/platform/repos/sample-org/payments-api",
                method="PUT",
                payload={"permission": []},
            )[0]
            == 400
        )
        _, _, grants_after_failure = _request(
            successful.base_url,
            "/orgs/sample-org/teams/platform/repos",
        )
        assert _json(grants_after_failure) == _json(grants)

    def test_given_independent_servers_when_one_is_mutated_then_other_state_is_unchanged(
        self, github_fake_factory: GitHubFakeFactory
    ) -> None:
        seed_repositories = [
            {
                "id": 9001,
                "name": "only-here",
                "full_name": "sample-org/only-here",
                "owner": "sample-org",
                "private": False,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.invalid/sample-org/only-here",
            }
        ]
        first = github_fake_factory(
            seed={
                "repositories": seed_repositories,
                "workflows": [],
                "team_grants": [],
                "rulesets": [],
                "collaborators": [],
            }
        )
        second = github_fake_factory()
        seed_repositories.clear()

        first_names = {
            item["name"]
            for item in _json(_request(first.base_url, "/orgs/sample-org/repos")[2])
        }
        second_names = {
            item["name"]
            for item in _json(_request(second.base_url, "/orgs/sample-org/repos")[2])
        }
        assert first_names == {"only-here"}
        assert second_names == {"payments-api", "web-portal"}

    def test_given_cross_organization_repository_when_changing_team_grant_then_returns_not_found_without_changes(
        self, github_fake_factory: GitHubFakeFactory
    ) -> None:
        seed_path = Path(__file__).resolve().parents[1] / "fakes" / "github_seed.json"
        seed = json.loads(seed_path.read_text(encoding="utf-8"))
        seed["repositories"].append(
            {
                "id": 9001,
                "name": "external-service",
                "full_name": "other-org/external-service",
                "owner": "other-org",
                "private": True,
                "archived": False,
                "default_branch": "main",
                "html_url": "https://github.invalid/other-org/external-service",
            }
        )
        server = github_fake_factory(seed=seed)

        def all_team_grants() -> dict[str, Any]:
            teams = _json(_request(server.base_url, "/orgs/sample-org/teams")[2])
            return {
                team["slug"]: _json(
                    _request(
                        server.base_url,
                        f"/orgs/sample-org/teams/{team['slug']}/repos",
                    )[2]
                )
                for team in teams
            }

        initial_grants = all_team_grants()
        grant_path = "/orgs/sample-org/teams/platform/repos/other-org/external-service"
        assert (
            _request(
                server.base_url,
                grant_path,
                method="PUT",
                payload={"permission": "maintain"},
            )[0]
            == 404
        )
        assert all_team_grants() == initial_grants

        assert _request(server.base_url, grant_path, method="DELETE")[0] == 404
        assert all_team_grants() == initial_grants

    def test_given_thread_start_failure_when_server_restarts_then_socket_is_released(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        server = GitHubFakeServer()

        def fail_start(thread: threading.Thread) -> None:
            del thread
            raise RuntimeError("synthetic thread startup failure")

        with monkeypatch.context() as patcher:
            patcher.setattr(threading.Thread, "start", fail_start)
            with pytest.raises(RuntimeError, match="startup failure"):
                server.start()

        server.start()
        assert _request(server.base_url, "/orgs/sample-org/repos")[0] == 200
        base_url = server.base_url
        server.stop()
        server.stop()
        with pytest.raises(urllib.error.URLError):
            urllib.request.urlopen(f"{base_url}/orgs/sample-org/repos", timeout=1)
