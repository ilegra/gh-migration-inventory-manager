"""Smoke acceptance tests verifying isolated template spreadsheet provisioning."""

from __future__ import annotations

import os

import pytest

from gh_migration_inventory_manager.google import Spreadsheet


@pytest.mark.acceptance
def test_given_acceptance_template_when_provisioning_isolated_spreadsheet_then_all_tabs_start_clean(
    isolated_spreadsheet: Spreadsheet,
) -> None:
    """Verify the acceptance harness clones a clean, isolated spreadsheet from the template."""
    template_id = os.environ.get(
        "ACCEPTANCE_TEMPLATE_SPREADSHEET_ID",
        "1OHfHTCeK-_ZDUprDcxRIH00hBIAmlFHCAz75MaRb9Kg",
    )
    assert isolated_spreadsheet.id != template_id
    isolated_spreadsheet.validate()

    for tab_name in ("Inventario", "Workflows", "Topology", "Policies"):
        tab_sheet = Spreadsheet(
            id=isolated_spreadsheet.id,
            credentials=isolated_spreadsheet.credentials,
            sheet_name=tab_name,
        )
        assert tab_sheet.get_all_rows() == []
