"""Acceptance tests for Bitbucket Cloud workflow project collection and lookup (#251)."""

from __future__ import annotations

import io
import json
import logging
import threading
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from gh_migration_inventory_manager import PipelineInventory, Spreadsheet
from gh_migration_inventory_manager.cli import build_parser, run_cli


@pytest.fixture
def local_jenkins_bitbucket_cloud_api() -> Generator[str, None, None]:
    """Start an ephemeral local HTTP server mimicking a Jenkins controller with Bitbucket Cloud jobs."""
    base_url_holder: dict[str, str] = {"base_url": ""}

    tf_config_xml = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.plugins.git.GitSCM">
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>git@ssh.bitbucket.org:my-workspace/terraform-module-sqs-amz.git</url>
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

    multibranch_config_xml = """<?xml version='1.1' encoding='UTF-8'?>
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

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            del format, args

        def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_xml(self, xml_text: str, status: int = 200) -> None:
            body = xml_text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0].rstrip("/")
            base_url = base_url_holder["base_url"]

            if path == "/api/json":
                self._send_json(
                    {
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
                                "sources": [
                                    {
                                        "source": {
                                            "_class": "com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource"
                                        }
                                    }
                                ],
                            },
                        ]
                    }
                )
                return

            if path == "/job/Terraform-Modules/api/json":
                self._send_json(
                    {
                        "jobs": [
                            {
                                "name": "terraform-module-sqs-amz",
                                "url": f"{base_url}/job/Terraform-Modules/job/terraform-module-sqs-amz/",
                                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                            }
                        ]
                    }
                )
                return

            if path == "/job/Terraform-Modules/job/terraform-module-sqs-amz/config.xml":
                self._send_xml(tf_config_xml)
                return

            if path == "/job/billing-ci/config.xml":
                self._send_xml(multibranch_config_xml)
                return

            self._send_json({"error": "not found"}, status=404)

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


@pytest.mark.acceptance
def test_given_bitbucket_cloud_jenkins_jobs_when_scraping_via_cli_and_querying_by_project_and_repo_then_persists_blank_project_and_matches_workflows(
    isolated_spreadsheet: Spreadsheet,
    gcp_credentials_path: str,
    local_jenkins_bitbucket_cloud_api: str,
) -> None:
    """Verify Bitbucket Cloud Jenkins jobs persist blank project and match by Bitbucket project and repo slug."""
    parser = build_parser()
    args = parser.parse_args(
        [
            "scrape",
            "jenkins",
            "--url",
            local_jenkins_bitbucket_cloud_api,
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
    assert matched_tf[0].project == ""
    assert matched_tf[0].repository == "terraform-module-sqs-amz"
    assert (
        matched_tf[0].repository_url
        == "git@ssh.bitbucket.org:my-workspace/terraform-module-sqs-amz.git"
    )

    matched_billing = pipeline_inv.get_pipelines_for_repository(
        "finance-project", "billing-api"
    )
    assert len(matched_billing) == 1
    assert matched_billing[0].workflow_id == "billing-ci"
    assert matched_billing[0].project == ""
    assert matched_billing[0].repository == "billing-api"
    assert (
        matched_billing[0].repository_url
        == "https://bitbucket.org/my-workspace/billing-api"
    )


@pytest.mark.acceptance
def test_given_no_matching_workflows_when_querying_pipeline_inventory_by_repository_then_returns_empty_and_emits_warning_log(
    isolated_spreadsheet: Spreadsheet,
    gcp_credentials_path: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify empty get_pipelines_for_repository result emits a WARNING log for operator visibility."""
    pipeline_inv = PipelineInventory(
        spreadsheet_id=isolated_spreadsheet.id,
        credentials_path=gcp_credentials_path,
    )

    with caplog.at_level(logging.WARNING):
        matched = pipeline_inv.get_pipelines_for_repository(
            "terraform-project", "nonexistent-repo"
        )

    assert matched == []
    warning_messages = [
        rec.getMessage() for rec in caplog.records if rec.levelno == logging.WARNING
    ]
    assert any(
        "terraform-project" in msg and "nonexistent-repo" in msg
        for msg in warning_messages
    )
