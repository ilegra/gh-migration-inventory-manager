"""Unit tests for reusable synthetic GitHub state."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from fakes.github_state import GitHubFakeState


class TestGitHubFakeState:
    def test_given_default_seed_when_loading_then_reads_all_synthetic_resources(
        self,
    ) -> None:
        state = GitHubFakeState.load()

        assert [
            len(state.read(resource)) for resource in GitHubFakeState.RESOURCES
        ] == [
            2,
            2,
            2,
            1,
            1,
        ]
        assert state.read("repositories", owner="sample-org")[0]["full_name"] == (
            "sample-org/payments-api"
        )
        assert (
            state.read("workflows", repository="sample-org/payments-api")[0]["path"]
            == ".github/workflows/build.yml"
        )

    def test_given_two_instances_when_mutating_one_then_instances_and_seed_are_isolated(
        self,
    ) -> None:
        first = GitHubFakeState.load()
        second = GitHubFakeState.load()

        first.mutate(
            "repositories",
            "update",
            {"id": 1001, "archived": True},
        )

        assert first.read("repositories", id=1001)[0]["archived"] is True
        assert second.read("repositories", id=1001)[0]["archived"] is False
        assert (
            GitHubFakeState.load().read("repositories", id=1001)[0]["archived"] is False
        )

    def test_given_supported_mutations_when_creating_updating_and_deleting_then_state_changes(
        self,
    ) -> None:
        state = GitHubFakeState.load()
        created = state.mutate(
            "collaborators",
            "create",
            {
                "id": 5002,
                "repository": "sample-org/web-portal",
                "login": "synthetic-reviewer",
                "permission": "write",
            },
        )
        updated = state.mutate(
            "collaborators",
            "update",
            {"id": 5002, "permission": "maintain"},
        )
        deleted = state.mutate("collaborators", "delete", {"id": 5002})

        assert created["permission"] == "write"
        assert updated["permission"] == "maintain"
        assert deleted["login"] == "synthetic-reviewer"
        assert state.read("collaborators", id=5002) == []

    def test_given_invalid_mutation_when_mutating_then_state_is_unchanged(self) -> None:
        state = GitHubFakeState.load()
        before = state.read("workflows")

        with pytest.raises(ValueError, match="Unknown repository reference"):
            state.mutate(
                "workflows",
                "create",
                {
                    "id": 2003,
                    "repository": "missing-org/missing-repo",
                    "name": "Invalid",
                    "path": ".github/workflows/invalid.yml",
                    "state": "active",
                },
            )

        assert state.read("workflows") == before

    def test_given_mutable_read_result_when_modified_then_state_is_unchanged(
        self,
    ) -> None:
        state = GitHubFakeState.load()
        workflow = state.read("workflows", id=2001)[0]
        workflow["name"] = "Changed outside state"

        assert state.read("workflows", id=2001)[0]["name"] == "Build and test"

    def test_given_invalid_seed_when_loading_then_rejects_missing_resources_and_references(
        self, tmp_path: Path
    ) -> None:
        seed: dict[str, Any] = json.loads(
            Path(__file__)
            .parents[1]
            .joinpath("fakes", "github_seed.json")
            .read_text(encoding="utf-8")
        )
        missing_path = tmp_path / "missing-resource.json"
        missing_path.write_text(json.dumps({}), encoding="utf-8")

        with pytest.raises(ValueError, match="missing"):
            GitHubFakeState.load(missing_path)

        malformed = deepcopy(seed)
        malformed["team_grants"][0]["repository"] = "missing/repository"
        invalid_path = tmp_path / "invalid-reference.json"
        invalid_path.write_text(json.dumps(malformed), encoding="utf-8")

        with pytest.raises(ValueError, match="Unknown repository reference"):
            GitHubFakeState.load(invalid_path)

        duplicate = deepcopy(seed)
        duplicate["repositories"][1]["id"] = duplicate["repositories"][0]["id"]
        duplicate_path = tmp_path / "duplicate-id.json"
        duplicate_path.write_text(json.dumps(duplicate), encoding="utf-8")

        with pytest.raises(ValueError, match="Duplicate repositories id"):
            GitHubFakeState.load(duplicate_path)

    def test_given_unreadable_seed_when_loading_then_propagates_file_error(
        self, tmp_path: Path
    ) -> None:
        with pytest.raises(FileNotFoundError):
            GitHubFakeState.load(tmp_path / "not-present.json")

    def test_given_unknown_resource_or_operation_when_reading_or_mutating_then_rejects_input(
        self,
    ) -> None:
        state = GitHubFakeState.load()

        with pytest.raises(ValueError, match="Unknown GitHub fake resource"):
            state.read("issues")
        with pytest.raises(ValueError, match="Unsupported mutation operation"):
            state.mutate("repositories", "replace", {"id": 1001})
