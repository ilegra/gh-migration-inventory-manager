"""Validated, isolated in-memory state for the local GitHub fake."""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any, ClassVar, cast


class GitHubFakeState:
    """Load synthetic GitHub resources and expose atomic in-memory operations.

    Resource reads and mutation results are defensive copies. Supported mutations
    are ``create``, ``update`` (merge fields), and ``delete``; every write is
    validated against the complete candidate state before it becomes visible.
    """

    RESOURCES: ClassVar[tuple[str, ...]] = (
        "repositories",
        "workflows",
        "team_grants",
        "rulesets",
        "collaborators",
    )
    _REQUIRED_FIELDS: ClassVar[dict[str, dict[str, type[object]]]] = {
        "repositories": {
            "id": int,
            "name": str,
            "full_name": str,
            "owner": str,
            "private": bool,
            "archived": bool,
            "default_branch": str,
            "html_url": str,
        },
        "workflows": {
            "id": int,
            "repository": str,
            "name": str,
            "path": str,
            "state": str,
        },
        "team_grants": {
            "id": int,
            "team": str,
            "repository": str,
            "permission": str,
        },
        "rulesets": {
            "id": int,
            "repository": str,
            "name": str,
            "target": str,
            "enforcement": str,
            "rules": list,
        },
        "collaborators": {
            "id": int,
            "repository": str,
            "login": str,
            "permission": str,
        },
    }
    _REPOSITORY_REFERENCES: ClassVar[tuple[str, ...]] = (
        "workflows",
        "team_grants",
        "rulesets",
        "collaborators",
    )

    def __init__(self, resources: Mapping[str, object]) -> None:
        """Create an independent state instance from validated resource data."""
        copied = deepcopy(dict(resources))
        self._validate_resources(copied)
        self._resources = cast(dict[str, list[dict[str, Any]]], copied)

    @classmethod
    def load(cls, seed_path: str | Path | None = None) -> GitHubFakeState:
        """Load and validate a JSON seed file.

        ``seed_path`` defaults to the reusable synthetic seed shipped beside this
        module. Invalid JSON and invalid resource data raise ``ValueError``;
        filesystem errors are allowed to propagate to the caller.
        """
        path = (
            Path(seed_path)
            if seed_path is not None
            else Path(__file__).with_name("github_seed.json")
        )
        try:
            with path.open(encoding="utf-8") as seed_file:
                data = json.load(seed_file, parse_constant=cls._reject_json_constant)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError(f"Invalid GitHub fake seed JSON: {path}") from error
        if not isinstance(data, dict):
            raise ValueError("GitHub fake seed must contain a JSON object")
        return cls(data)

    def read(self, resource: str, **filters: object) -> list[dict[str, Any]]:
        """Return defensive copies of matching records in seed order."""
        records = self._get_resource(resource)
        return deepcopy(
            [
                record
                for record in records
                if all(record.get(key) == value for key, value in filters.items())
            ]
        )

    def mutate(
        self, resource: str, operation: str, payload: Mapping[str, object]
    ) -> dict[str, Any]:
        """Atomically create, merge-update, or delete one resource record.

        Mutations identify existing records by their integer ``id``. A create
        payload must include an unused id; update and delete payloads must
        identify an existing record. The affected record is returned as a copy.
        """
        self._get_resource(resource)
        if operation not in {"create", "update", "delete"}:
            raise ValueError(f"Unsupported mutation operation: {operation}")
        if not isinstance(payload, Mapping):
            raise ValueError("Mutation payload must be a mapping")

        candidate = deepcopy(self._resources)
        candidate_records = candidate[resource]
        payload_copy = deepcopy(dict(payload))
        record_id = payload_copy.get("id")
        if type(record_id) is not int or record_id < 0:
            raise ValueError("Mutation payload must contain a non-negative integer id")
        if not self._is_json_value(payload_copy):
            raise ValueError("Mutation payload must contain only JSON values")
        if operation == "delete" and set(payload_copy) != {"id"}:
            raise ValueError("Delete payload must contain only the record id")
        index = next(
            (
                position
                for position, record in enumerate(candidate_records)
                if record.get("id") == record_id
            ),
            None,
        )

        if operation == "create":
            if index is not None:
                raise ValueError(f"Duplicate {resource} id: {record_id}")
            candidate_records.append(payload_copy)
            changed_record = payload_copy
        elif index is None:
            raise ValueError(f"Unknown {resource} id: {record_id}")
        elif operation == "update":
            candidate_records[index].update(payload_copy)
            changed_record = candidate_records[index]
        else:
            changed_record = candidate_records.pop(index)

        self._validate_resources(candidate)
        self._resources = candidate
        return deepcopy(changed_record)

    @classmethod
    def _validate_resources(cls, resources: dict[str, Any]) -> None:
        if set(resources) != set(cls.RESOURCES):
            missing = sorted(set(cls.RESOURCES) - set(resources))
            unknown = sorted(set(resources) - set(cls.RESOURCES))
            raise ValueError(
                f"Invalid GitHub fake resources (missing={missing}, unknown={unknown})"
            )

        for resource in cls.RESOURCES:
            records = resources[resource]
            if not isinstance(records, list):
                raise ValueError(f"GitHub fake resource '{resource}' must be a list")
            identifiers: set[int] = set()
            for record in records:
                if not isinstance(record, dict):
                    raise ValueError(
                        f"Records in GitHub fake resource '{resource}' must be objects"
                    )
                cls._validate_record(resource, record)
                record_id = record["id"]
                if record_id in identifiers:
                    raise ValueError(f"Duplicate {resource} id: {record_id}")
                identifiers.add(record_id)

        repository_names = {record["full_name"] for record in resources["repositories"]}
        for resource in cls._REPOSITORY_REFERENCES:
            for record in resources[resource]:
                if record["repository"] not in repository_names:
                    raise ValueError(
                        f"Unknown repository reference in {resource}: "
                        f"{record['repository']}"
                    )

    @classmethod
    def _validate_record(cls, resource: str, record: dict[str, Any]) -> None:
        required_fields = cls._REQUIRED_FIELDS[resource]
        for field, expected_type in required_fields.items():
            if field not in record or type(record[field]) is not expected_type:
                raise ValueError(
                    f"Invalid or missing '{field}' in GitHub fake resource '{resource}'"
                )
        if isinstance(record["id"], bool) or record["id"] < 0:
            raise ValueError(f"Invalid id in GitHub fake resource '{resource}'")
        if any(not cls._is_json_value(value) for value in record.values()):
            raise ValueError(f"Non-JSON value in GitHub fake resource '{resource}'")
        for field, expected_type in required_fields.items():
            if expected_type is str and not record[field].strip():
                raise ValueError(
                    f"'{field}' in GitHub fake resource '{resource}' must not be empty"
                )
        if resource == "repositories":
            owner, name = record["owner"], record["name"]
            if record["full_name"] != f"{owner}/{name}":
                raise ValueError("Repository full_name must match owner/name")
        elif resource == "rulesets" and not all(
            isinstance(rule, dict) for rule in record["rules"]
        ):
            raise ValueError("Ruleset rules must be JSON objects")

    def _get_resource(self, resource: str) -> list[dict[str, Any]]:
        if resource not in self.RESOURCES:
            raise ValueError(f"Unknown GitHub fake resource: {resource}")
        return self._resources[resource]

    @classmethod
    def _reject_json_constant(cls, value: str) -> None:
        raise ValueError(f"Invalid JSON constant: {value}")

    @classmethod
    def _is_json_value(cls, value: object) -> bool:
        if value is None or type(value) in {str, int, bool}:
            return True
        if type(value) is float:
            return value == value and value not in {float("inf"), float("-inf")}
        if isinstance(value, list):
            return all(cls._is_json_value(item) for item in value)
        if isinstance(value, dict):
            return all(
                isinstance(key, str) and cls._is_json_value(item)
                for key, item in value.items()
            )
        return False
