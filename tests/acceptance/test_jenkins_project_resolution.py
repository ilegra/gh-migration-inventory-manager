from __future__ import annotations

import io
import json
import logging
import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from gh_migration_inventory_manager import (
    Inventory,
    InventoryRecord,
    PipelineInventory,
    Spreadsheet,
)
from gh_migration_inventory_manager.cli import build_parser, run_cli


def _start_fake_jenkins_server(
    routes: dict[str, tuple[str, Any]],
) -> Generator[str, None, None]:
    base_url_holder: dict[str, str] = {"base_url": ""}

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            del format, args

        def _send_bytes(
            self, content_type: str, body: bytes, status: int = 200
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0].rstrip("/")
            base_url = base_url_holder["base_url"]
            entry = routes.get(path)
            if entry is None:
                self._send_bytes(
                    "application/json",
                    json.dumps({"error": "not found"}).encode("utf-8"),
                    status=404,
                )
                return

            kind, payload = entry
            if callable(payload):
                payload = payload(base_url)

            if kind == "json":
                self._send_bytes(
                    "application/json",
                    json.dumps(payload).encode("utf-8"),
                )
            else:
                self._send_bytes("application/xml", str(payload).encode("utf-8"))

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    base_url_holder["base_url"] = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield base_url_holder["base_url"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def local_jenkins_matched_jobs_api() -> Generator[str, None, None]:
    github_config_xml = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.plugins.git.GitSCM">
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>https://github.com/naturapay/terraform-module-sqs-amz.git</url>
        </hudson.plugins.git.UserRemoteConfig>
      </userRemoteConfigs>
      <branches>
        <hudson.plugins.git.BranchSpec>
          <name>*/main</name>
        </hudson.plugins.git.BranchSpec>
      </branches>
    </scm>
    <scriptPath>Jenkinsfile</scriptPath>
  </definition>
</flow-definition>
"""

    bitbucket_cloud_config_xml = """<?xml version='1.1' encoding='UTF-8'?>
<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources class="jenkins.branch.MultiBranchProject$BranchSourceList">
    <data>
      <jenkins.branch.BranchSource>
        <source class="com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource">
          <serverUrl>https://bitbucket.org/</serverUrl>
          <repoOwner>my-workspace</repoOwner>
          <repository>billing-api</repository>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
  <factory class="org.jenkinsci.plugins.workflow.multibranch.WorkflowBranchProjectFactory">
    <scriptPath>Jenkinsfile</scriptPath>
  </factory>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
"""

    routes: dict[str, tuple[str, Any]] = {
        "/api/json": (
            "json",
            lambda base_url: {
                "jobs": [
                    {
                        "name": "Terraform-Modules",
                        "url": f"{base_url}/job/Terraform-Modules/",
                        "_class": "com.cloudbees.hudson.plugins.folder.Folder",
                    },
                    {
                        "name": "billing-ci",
                        "url": f"{base_url}/job/billing-ci/",
                        "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                    },
                ]
            },
        ),
        "/job/Terraform-Modules/api/json": (
            "json",
            lambda base_url: {
                "jobs": [
                    {
                        "name": "terraform-module-sqs-amz",
                        "url": f"{base_url}/job/Terraform-Modules/job/terraform-module-sqs-amz/",
                        "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                    }
                ]
            },
        ),
        "/job/Terraform-Modules/job/terraform-module-sqs-amz/config.xml": (
            "xml",
            github_config_xml,
        ),
        "/job/billing-ci/config.xml": ("xml", bitbucket_cloud_config_xml),
    }
    yield from _start_fake_jenkins_server(routes)


@pytest.fixture
def local_jenkins_unmatched_and_standalone_api() -> Generator[str, None, None]:
    unmatched_github_xml = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.plugins.git.GitSCM">
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>https://github.com/naturapay/unmatched-app.git</url>
        </hudson.plugins.git.UserRemoteConfig>
      </userRemoteConfigs>
    </scm>
    <scriptPath>Jenkinsfile</scriptPath>
  </definition>
</flow-definition>
"""

    ambiguous_bb_xml = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.plugins.git.GitSCM">
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>git@ssh.bitbucket.org:my-workspace/shared-lib.git</url>
        </hudson.plugins.git.UserRemoteConfig>
      </userRemoteConfigs>
    </scm>
    <scriptPath>Jenkinsfile</scriptPath>
  </definition>
</flow-definition>
"""

    standalone_xml = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition">
    <script>node { sh 'echo cleanup' }</script>
  </definition>
</flow-definition>
"""

    routes: dict[str, tuple[str, Any]] = {
        "/api/json": (
            "json",
            lambda base_url: {
                "jobs": [
                    {
                        "name": "Apps",
                        "url": f"{base_url}/job/Apps/",
                        "_class": "com.cloudbees.hudson.plugins.folder.Folder",
                    },
                    {
                        "name": "Shared",
                        "url": f"{base_url}/job/Shared/",
                        "_class": "com.cloudbees.hudson.plugins.folder.Folder",
                    },
                    {
                        "name": "Infraestrutura",
                        "url": f"{base_url}/job/Infraestrutura/",
                        "_class": "com.cloudbees.hudson.plugins.folder.Folder",
                    },
                ]
            },
        ),
        "/job/Apps/api/json": (
            "json",
            lambda base_url: {
                "jobs": [
                    {
                        "name": "unmatched-app",
                        "url": f"{base_url}/job/Apps/job/unmatched-app/",
                        "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                    }
                ]
            },
        ),
        "/job/Shared/api/json": (
            "json",
            lambda base_url: {
                "jobs": [
                    {
                        "name": "shared-lib-ci",
                        "url": f"{base_url}/job/Shared/job/shared-lib-ci/",
                        "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                    }
                ]
            },
        ),
        "/job/Infraestrutura/api/json": (
            "json",
            lambda base_url: {
                "jobs": [
                    {
                        "name": "nightly-cleanup",
                        "url": f"{base_url}/job/Infraestrutura/job/nightly-cleanup/",
                        "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                    }
                ]
            },
        ),
        "/job/Apps/job/unmatched-app/config.xml": ("xml", unmatched_github_xml),
        "/job/Shared/job/shared-lib-ci/config.xml": ("xml", ambiguous_bb_xml),
        "/job/Infraestrutura/job/nightly-cleanup/config.xml": ("xml", standalone_xml),
    }
    yield from _start_fake_jenkins_server(routes)


@pytest.mark.acceptance
def test_given_populated_inventario_and_github_or_bitbucket_cloud_jenkins_jobs_when_scraping_via_cli_then_resolves_project_from_inventario_and_matches_lookup(
    isolated_spreadsheet: Spreadsheet,
    gcp_credentials_path: str,
    local_jenkins_matched_jobs_api: str,
) -> None:
    repo_inv = Inventory(
        spreadsheet_id=isolated_spreadsheet.id,
        credentials_path=gcp_credentials_path,
    )
    repo_inv.sync_records(
        [
            InventoryRecord(
                name="terraform-module-sqs-amz",
                project="terraform-project",
            ),
            InventoryRecord(
                name="billing-api",
                project="finance-project",
            ),
        ]
    )

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "jenkins",
            "--url",
            local_jenkins_matched_jobs_api,
            "--spreadsheet-id",
            isolated_spreadsheet.id,
            "--credentials-path",
            gcp_credentials_path,
        ]
    )
    out_buf = io.StringIO()
    err_buf = io.StringIO()

    synced_count = run_cli(args, out_stream=out_buf, err_stream=err_buf)

    assert err_buf.getvalue() == ""
    assert synced_count == 2

    pipeline_inv = PipelineInventory(
        spreadsheet_id=isolated_spreadsheet.id,
        credentials_path=gcp_credentials_path,
    )

    matched_tf = pipeline_inv.get_pipelines_for_repository(
        "terraform-project", "terraform-module-sqs-amz"
    )
    assert len(matched_tf) == 1
    assert matched_tf[0].workflow_id == "Terraform-Modules/terraform-module-sqs-amz"
    assert matched_tf[0].project == "terraform-project"
    assert matched_tf[0].repository == "terraform-module-sqs-amz"
    assert (
        matched_tf[0].repository_association
        == "terraform-project/terraform-module-sqs-amz"
    )

    matched_billing = pipeline_inv.get_pipelines_for_repository(
        "finance-project", "billing-api"
    )
    assert len(matched_billing) == 1
    assert matched_billing[0].workflow_id == "billing-ci"
    assert matched_billing[0].project == "finance-project"
    assert matched_billing[0].repository == "billing-api"
    assert matched_billing[0].repository_association == "finance-project/billing-api"


@pytest.mark.acceptance
def test_given_unmatched_ambiguous_and_standalone_jenkins_jobs_when_scraping_via_cli_then_leaves_project_blank_and_emits_warning_logs(
    isolated_spreadsheet: Spreadsheet,
    gcp_credentials_path: str,
    local_jenkins_unmatched_and_standalone_api: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    repo_inv = Inventory(
        spreadsheet_id=isolated_spreadsheet.id,
        credentials_path=gcp_credentials_path,
    )
    repo_inv.sync_records(
        [
            InventoryRecord(name="shared-lib", project="proj-a"),
            InventoryRecord(name="shared-lib", project="proj-b"),
        ]
    )

    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "jenkins",
            "--url",
            local_jenkins_unmatched_and_standalone_api,
            "--spreadsheet-id",
            isolated_spreadsheet.id,
            "--credentials-path",
            gcp_credentials_path,
        ]
    )
    out_buf = io.StringIO()
    err_buf = io.StringIO()

    with caplog.at_level(logging.WARNING):
        synced_count = run_cli(args, out_stream=out_buf, err_stream=err_buf)

    assert err_buf.getvalue() == ""
    assert synced_count == 3

    pipeline_inv = PipelineInventory(
        spreadsheet_id=isolated_spreadsheet.id,
        credentials_path=gcp_credentials_path,
    )
    all_pipelines = {p.workflow_id: p for p in pipeline_inv.get_all_pipelines()}

    assert all_pipelines["Apps/unmatched-app"].project == ""
    assert all_pipelines["Apps/unmatched-app"].repository == "unmatched-app"
    assert all_pipelines["Shared/shared-lib-ci"].project == ""
    assert all_pipelines["Shared/shared-lib-ci"].repository == "shared-lib"
    assert all_pipelines["Infraestrutura/nightly-cleanup"].project == ""
    assert all_pipelines["Infraestrutura/nightly-cleanup"].repository == ""

    warnings = [
        rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING
    ]
    assert any(
        "Apps/unmatched-app" in msg and "unmatched-app" in msg for msg in warnings
    )
    assert any(
        "Shared/shared-lib-ci" in msg
        and "shared-lib" in msg
        and "proj-a" in msg
        and "proj-b" in msg
        for msg in warnings
    )
    assert any("Infraestrutura/nightly-cleanup" in msg for msg in warnings)
