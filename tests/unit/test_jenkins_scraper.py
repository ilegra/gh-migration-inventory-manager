"""Unit tests for Jenkins transport client and JenkinsPipelineScraper."""

from __future__ import annotations

import argparse
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import pytest
import urllib3
from urllib3.exceptions import TimeoutError

from gh_migration_inventory_manager.jenkins_scrap import (
    JenkinsClient,
    JenkinsPipelineScraper,
    JenkinsScraperProvider,
    JenkinsTransport,
)
from gh_migration_inventory_manager.scrap import (
    BasicAuthenticator,
    PipelineTrigger,
    PipelineType,
    ScraperAuthenticationError,
    ScraperConnectionError,
    ScraperError,
    TokenAuthenticator,
)


def _make_http_response(
    status: int, data: dict[str, Any] | str | bytes = b""
) -> MagicMock:
    """Helper to mock an HTTP response from urllib3."""
    resp = MagicMock()
    resp.status = status
    if isinstance(data, dict):
        resp.data = json.dumps(data).encode("utf-8")
    elif isinstance(data, str):
        resp.data = data.encode("utf-8")
    else:
        resp.data = data
    return resp


# --- JenkinsClient Tests ---


def test_given_valid_base_url_when_initializing_client_then_strips_trailing_slash() -> (
    None
):
    """Test URL normalization strips trailing slashes."""
    client = JenkinsClient("http://jenkins.example.com:8080/prefix/")
    assert client.base_url == "http://jenkins.example.com:8080/prefix"


def test_given_empty_base_url_when_initializing_client_then_raises_value_error() -> (
    None
):
    """Test initializing with empty base URL raises ValueError."""
    with pytest.raises(ValueError, match="Jenkins URL cannot be empty"):
        JenkinsClient("   ")


def test_given_unsupported_scheme_when_initializing_client_then_raises_value_error() -> (
    None
):
    """Test non-HTTP URL schemes raise ValueError."""
    with pytest.raises(ValueError, match="Unsupported URL scheme 'ftp'"):
        JenkinsClient("ftp://jenkins.example.com")


def test_given_basic_auth_when_requesting_then_sends_authorization_header() -> None:
    """Test JenkinsClient attaches Basic authentication header."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    # 1st call: crumb (404), 2nd call: api/json (200)
    mock_pool.request.side_effect = [
        _make_http_response(404),
        _make_http_response(200, {"jobs": []}),
    ]

    auth = BasicAuthenticator(username="admin", password="password123")
    client = JenkinsClient("http://jenkins:8080", auth=auth, pool_manager=mock_pool)

    data = client.get_json("")

    assert data == {"jobs": []}
    headers = mock_pool.request.call_args[1]["headers"]
    assert "Authorization" in headers
    assert headers["Authorization"].startswith("Basic ")


def test_given_token_auth_when_requesting_then_sends_bearer_header() -> None:
    """Test JenkinsClient attaches Bearer token authorization header."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.side_effect = [
        _make_http_response(404),
        _make_http_response(200, {"jobs": []}),
    ]

    auth = TokenAuthenticator(token="jenkins-api-token-xyz")
    client = JenkinsClient("http://jenkins:8080", auth=auth, pool_manager=mock_pool)

    client.get_json("")

    headers = mock_pool.request.call_args[1]["headers"]
    assert headers["Authorization"] == "Bearer jenkins-api-token-xyz"


def test_given_crumb_issuer_available_when_requesting_then_sends_crumb_headers() -> (
    None
):
    """Test Jenkins CSRF crumb is fetched and sent in subsequent requests."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.side_effect = [
        _make_http_response(
            200,
            {"crumbRequestField": "Jenkins-Crumb", "crumb": "7b8a9c0d1e2f3a4b"},
        ),
        _make_http_response(200, {"jobs": []}),
    ]

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    data = client.get_json("")

    assert data == {"jobs": []}
    second_call_headers = mock_pool.request.call_args_list[1][1]["headers"]
    assert second_call_headers["Jenkins-Crumb"] == "7b8a9c0d1e2f3a4b"


def test_given_http_401_or_403_when_fetching_json_then_raises_scraper_authentication_error() -> (
    None
):
    """Test HTTP 401 and 403 are translated to ScraperAuthenticationError."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(401, "Unauthorized")

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)

    with pytest.raises(ScraperAuthenticationError, match="HTTP 401"):
        client.get_json("")

    mock_pool.request.return_value = _make_http_response(403, "Forbidden")
    with pytest.raises(ScraperAuthenticationError, match="HTTP 403"):
        client.get_json("")


def test_given_http_404_when_fetching_json_then_raises_scraper_error() -> None:
    """Test HTTP 404 raises ScraperError describing missing endpoint."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(404, "Not Found")

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)

    with pytest.raises(ScraperError, match="HTTP 404"):
        client.get_json("job/missing-job")


def test_given_http_500_when_fetching_json_then_raises_scraper_error() -> None:
    """Test 5xx server errors raise ScraperError."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(500, "Internal Server Error")

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)

    with pytest.raises(ScraperError, match="HTTP 500"):
        client.get_json("")


def test_given_network_error_when_fetching_json_then_raises_scraper_connection_error() -> (
    None
):
    """Test connection timeouts or MaxRetryErrors translate to ScraperConnectionError."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.side_effect = TimeoutError("Connection timed out.")

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)

    with pytest.raises(ScraperConnectionError, match="Failed to connect to Jenkins"):
        client.get_json("")


def test_given_malformed_json_response_when_fetching_json_then_raises_scraper_error() -> (
    None
):
    """Test invalid non-JSON payloads raise ScraperError."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.side_effect = [
        _make_http_response(404),
        _make_http_response(200, "<html><body>Invalid HTML</body></html>"),
    ]

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)

    with pytest.raises(ScraperError, match="Failed to parse JSON response"):
        client.get_json("")


# --- JenkinsPipelineScraper Tests ---


def test_given_declarative_pipeline_job_when_scraping_then_resolves_pipeline_with_scm_and_file_path() -> (
    None
):
    """Test scraping a declarative pipeline job extracts SCM repository and Jenkinsfile."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    now_ts = int(datetime.now(UTC).timestamp() * 1000)
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "checkout-service-ci",
                "url": "http://jenkins:8080/job/checkout-service-ci/",
                "color": "blue",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "disabled": False,
                "lastBuild": {
                    "timestamp": now_ts,
                    "result": "SUCCESS",
                    "number": 42,
                },
                "actions": [
                    {
                        "causes": [
                            {"_class": "hudson.triggers.SCMTrigger$SCMTriggerCause"}
                        ]
                    }
                ],
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition",
                    "scriptPath": "Jenkinsfile",
                    "scm": {
                        "_class": "hudson.plugins.git.GitSCM",
                        "userRemoteConfigs": [
                            {"url": "https://github.com/company/checkout-service.git"}
                        ],
                        "branches": [{"name": "*/main"}],
                    },
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    p = pipelines[0]
    assert p.name == "checkout-service-ci"
    assert p.full_path == "checkout-service-ci"
    assert p.platform == "jenkins"
    assert p.pipeline_type == PipelineType.DECLARATIVE
    assert p.file_path == "Jenkinsfile"
    assert p.branch == "main"
    assert p.last_status == "SUCCESS"
    assert p.disabled is False
    assert PipelineTrigger.SCM_POLLING in p.triggers
    assert p.repository is not None
    assert p.repository.name == "checkout-service"
    assert p.repository.url == "https://github.com/company/checkout-service.git"


def test_given_multibranch_pipeline_job_when_scraping_then_resolves_multibranch_type_and_git_source() -> (
    None
):
    """Test multibranch pipeline resolves PipelineType.MULTIBRANCH and extracts sources."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "payment-api",
                "url": "http://jenkins:8080/job/payment-api/",
                "color": "blue",
                "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                "disabled": False,
                "sources": [
                    {
                        "source": {
                            "_class": "jenkins.plugins.git.GitSCMSource",
                            "remote": "git@github.com:org/payment-api.git",
                            "credentialsId": "git-deploy-key",
                        }
                    }
                ],
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    p = pipelines[0]
    assert p.name == "payment-api"
    assert p.pipeline_type == PipelineType.MULTIBRANCH
    assert p.repository is not None
    assert p.repository.url == "git@github.com:org/payment-api.git"


def test_given_freestyle_project_job_when_scraping_then_resolves_freestyle_type() -> (
    None
):
    """Test freestyle project maps to PipelineType.FREESTYLE."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "legacy-ant-build",
                "url": "http://jenkins:8080/job/legacy-ant-build/",
                "color": "red",
                "_class": "hudson.model.FreeStyleProject",
                "disabled": False,
                "lastBuild": {
                    "timestamp": 1729800000000,
                    "result": "FAILURE",
                    "number": 10,
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    p = pipelines[0]
    assert p.name == "legacy-ant-build"
    assert p.pipeline_type == PipelineType.FREESTYLE
    assert p.last_status == "FAILURE"


def test_given_nested_folder_hierarchy_when_scraping_then_recursively_traverses_all_folders() -> (
    None
):
    """Test folder items trigger sub-level API calls up to tree_depth."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"

    root_payload = {
        "jobs": [
            {
                "name": "backend",
                "url": "http://jenkins:8080/job/backend/",
                "_class": "com.cloudbees.hudson.plugins.folder.Folder",
            }
        ]
    }
    folder_payload = {
        "jobs": [
            {
                "name": "user-service",
                "url": "http://jenkins:8080/job/backend/job/user-service/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition",
                    "scriptPath": "Jenkinsfile",
                },
            }
        ]
    }

    mock_transport.get_json.side_effect = [root_payload, folder_payload]

    scraper = JenkinsPipelineScraper(client=mock_transport, tree_depth=3)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    p = pipelines[0]
    assert p.name == "user-service"
    assert p.full_path == "backend/user-service"
    assert p.pipeline_type == PipelineType.DECLARATIVE


def test_given_job_exceeding_max_tree_depth_when_scraping_then_stops_recursion_at_limit() -> (
    None
):
    """Test recursion terminates when current_depth reaches tree_depth."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "deep-folder",
                "url": "http://jenkins:8080/job/deep-folder/",
                "_class": "com.cloudbees.hudson.plugins.folder.Folder",
            }
        ]
    }

    # Set tree_depth=1 (cannot recurse into deep-folder)
    scraper = JenkinsPipelineScraper(client=mock_transport, tree_depth=1)
    pipelines = scraper.scrape()

    assert len(pipelines) == 0
    assert mock_transport.get_json.call_count == 1


def test_given_stale_job_exceeding_staleness_threshold_when_scraping_then_tags_staleness_in_metadata() -> (
    None
):
    """Test jobs older than staleness_days threshold have is_stale=True in metadata."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    # Build from 2020 (over 6 years old)
    old_timestamp = int(datetime(2020, 1, 1, tzinfo=UTC).timestamp() * 1000)

    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "archived-service",
                "url": "http://jenkins:8080/job/archived-service/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "lastBuild": {"timestamp": old_timestamp, "result": "SUCCESS"},
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport, staleness_days=180)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    assert pipelines[0].metadata["is_stale"] is True


def test_given_disabled_job_when_scraping_then_sets_disabled_true() -> None:
    """Test disabled job property is properly captured."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "deprecated-job",
                "url": "http://jenkins:8080/job/deprecated-job/",
                "color": "disabled",
                "disabled": True,
                "_class": "hudson.model.FreeStyleProject",
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    assert pipelines[0].disabled is True


def test_given_invalid_tree_depth_when_initializing_scraper_then_raises_value_error() -> (
    None
):
    """Test tree_depth less than 1 raises ValueError."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    with pytest.raises(ValueError, match="Tree depth must be at least 1"):
        JenkinsPipelineScraper(client=mock_transport, tree_depth=0)


def test_given_negative_staleness_days_when_initializing_scraper_then_raises_value_error() -> (
    None
):
    """Test negative staleness_days raises ValueError."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    with pytest.raises(ValueError, match="Staleness days cannot be negative"):
        JenkinsPipelineScraper(client=mock_transport, staleness_days=-5)


# --- JenkinsScraperProvider Tests ---


def test_given_cli_args_when_creating_scraper_then_builds_configured_jenkins_pipeline_scraper() -> (
    None
):
    """Test JenkinsScraperProvider builds JenkinsPipelineScraper from CLI arguments."""
    provider = JenkinsScraperProvider()
    args = argparse.Namespace(
        url="http://jenkins:8080",
        username="admin",
        password="secretpassword",
        token=None,
        tree_depth=4,
        staleness_days=90,
    )

    scraper = provider.create_scraper(args)

    assert isinstance(scraper, JenkinsPipelineScraper)
    assert scraper.tree_depth == 4
    assert scraper.staleness_days == 90
    assert scraper.client.base_url == "http://jenkins:8080"


def test_given_token_only_when_creating_scraper_then_configures_token_authenticator() -> (
    None
):
    """Test providing only token configures TokenAuthenticator on client."""
    provider = JenkinsScraperProvider()
    args = argparse.Namespace(
        url="https://ci.example.com",
        username=None,
        password=None,
        token="jenkins-pat-xyz",
        tree_depth=5,
        staleness_days=180,
    )

    scraper = provider.create_scraper(args)
    assert isinstance(scraper.client, JenkinsClient)
    assert isinstance(scraper.client.auth, TokenAuthenticator)


def test_given_job_with_shared_libraries_when_scraping_then_extracts_all_shared_components() -> (
    None
):
    """Test extracting shared libraries from build actions, properties, and script annotations."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    script_content = """
        @Library('script-lib-single@1.0') _
        @Library(['script-lib-array-1', 'script-lib-array-2@v2']) import com.corp.Utils

        pipeline {
            agent any
            stages {
                stage('Build') { steps { echo 'Building' } }
            }
        }
    """
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "modular-pipeline",
                "url": "http://jenkins:8080/job/modular-pipeline/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "lastBuild": {
                    "actions": [
                        {
                            "libraries": [
                                {"name": "action-lib"},
                                {"name": "script-lib-single"},
                            ]
                        }
                    ]
                },
                "property": [
                    {
                        "libraries": [
                            {"name": "property-lib"},
                        ]
                    }
                ],
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition",
                    "script": script_content,
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    expected_libs = [
        "action-lib",
        "property-lib",
        "script-lib-array-1",
        "script-lib-array-2",
        "script-lib-single",
    ]
    assert pipe.shared_components == expected_libs


def test_given_job_with_agent_labels_when_scraping_then_extracts_all_execution_environments() -> (
    None
):
    """Test extracting execution environments from assignedLabel, labelExpression, builtOn, and scripts."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    script_content = """
        pipeline {
            agent {
                label 'k8s-pod'
            }
            stages {
                stage('Test') {
                    steps {
                        echo 'testing'
                    }
                }
            }
        }
        node('windows-runner') {
            echo 'on windows'
        }
    """
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "multi-agent-job",
                "url": "http://jenkins:8080/job/multi-agent-job/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "assignedLabel": {"name": "assigned-label-docker"},
                "labelExpression": "linux && high-memory",
                "lastBuild": {
                    "builtOn": "agent-worker-42",
                },
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition",
                    "script": script_content,
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    expected_env = [
        "agent-worker-42",
        "assigned-label-docker",
        "k8s-pod",
        "linux && high-memory",
        "windows-runner",
    ]
    assert pipe.execution_environment == expected_env


def test_given_large_number_of_jobs_when_scraping_then_paginates_with_page_size() -> (
    None
):
    """Test windowed slice pagination fetches all pages until batch size < page_size."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"

    # 5 jobs across 3 pages with page_size=2: [2, 2, 1]
    mock_transport.get_json.side_effect = [
        {
            "jobs": [
                {
                    "name": "job-1",
                    "url": "http://jenkins/job-1",
                    "_class": "hudson.model.FreeStyleProject",
                },
                {
                    "name": "job-2",
                    "url": "http://jenkins/job-2",
                    "_class": "hudson.model.FreeStyleProject",
                },
            ]
        },
        {
            "jobs": [
                {
                    "name": "job-3",
                    "url": "http://jenkins/job-3",
                    "_class": "hudson.model.FreeStyleProject",
                },
                {
                    "name": "job-4",
                    "url": "http://jenkins/job-4",
                    "_class": "hudson.model.FreeStyleProject",
                },
            ]
        },
        {
            "jobs": [
                {
                    "name": "job-5",
                    "url": "http://jenkins/job-5",
                    "_class": "hudson.model.FreeStyleProject",
                },
            ]
        },
    ]

    scraper = JenkinsPipelineScraper(client=mock_transport, page_size=2)
    pipelines = scraper.scrape()

    assert len(pipelines) == 5
    assert [p.name for p in pipelines] == [
        "job-1",
        "job-2",
        "job-3",
        "job-4",
        "job-5",
    ]
    assert mock_transport.get_json.call_count == 3


def test_given_folder_exact_multiple_of_page_size_when_next_page_returns_http_500_then_terminates_gracefully() -> (
    None
):
    """Test Jenkins Stapler HTTP 500 IndexOutOfBoundsException on boundary terminates pagination."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"

    mock_transport.get_json.side_effect = [
        {
            "jobs": [
                {
                    "name": "job-1",
                    "url": "http://jenkins/job-1",
                    "_class": "hudson.model.FreeStyleProject",
                },
                {
                    "name": "job-2",
                    "url": "http://jenkins/job-2",
                    "_class": "hudson.model.FreeStyleProject",
                },
            ]
        },
        ScraperError(
            "Jenkins API returned HTTP 500 for endpoint '': IndexOutOfBoundsException: 2"
        ),
    ]

    scraper = JenkinsPipelineScraper(client=mock_transport, page_size=2)
    pipelines = scraper.scrape()

    assert len(pipelines) == 2
    assert [p.name for p in pipelines] == ["job-1", "job-2"]
    assert mock_transport.get_json.call_count == 2


def test_given_invalid_page_size_when_initializing_scraper_then_raises_value_error() -> (
    None
):
    """Test page_size less than 1 raises ValueError."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    with pytest.raises(ValueError, match="Page size must be at least 1"):
        JenkinsPipelineScraper(client=mock_transport, page_size=0)

    with pytest.raises(ValueError, match="Page size must be at least 1"):
        JenkinsPipelineScraper(client=mock_transport, page_size=-10)


def test_given_cli_page_size_arg_when_creating_scraper_then_configures_page_size() -> (
    None
):
    """Test JenkinsScraperProvider configures page_size from CLI argument."""
    provider = JenkinsScraperProvider()
    args = argparse.Namespace(
        url="http://jenkins:8080",
        username=None,
        password=None,
        token=None,
        tree_depth=5,
        staleness_days=180,
        page_size=500,
    )

    scraper = provider.create_scraper(args)
    assert scraper.page_size == 500


# --- SCM URL Parsing and Advanced Extraction Tests ---


def test_given_bitbucket_server_http_url_when_parsing_scm_url_then_extracts_project_and_repo() -> (
    None
):
    """Test Bitbucket Server HTTP /scm/<project>/<repo>.git extraction."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "https://bitbucket.example.com/scm/CORE/payment-service.git"
    )
    assert proj == "CORE"
    assert repo == "payment-service"


def test_given_bitbucket_server_browse_url_when_parsing_scm_url_then_extracts_project_and_repo() -> (
    None
):
    """Test Bitbucket Server web/browse /projects/<project>/repos/<repo> extraction."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "https://bitbucket.example.com/projects/PAY/repos/gateway-service/browse?at=refs%2Fheads%2Fmain"
    )
    assert proj == "PAY"
    assert repo == "gateway-service"


def test_given_bitbucket_server_ssh_url_when_parsing_scm_url_then_extracts_project_and_repo() -> (
    None
):
    """Test Bitbucket Server SSH URL with port extraction."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "ssh://git@bitbucket.corp.internal:7999/INFRA/deploy-tools.git"
    )
    assert proj == "INFRA"
    assert repo == "deploy-tools"


def test_given_scp_style_ssh_url_when_parsing_scm_url_then_extracts_project_and_repo() -> (
    None
):
    """Test SCP-style SSH url git@host:project/repo.git extraction."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "git@bitbucket.internal:FINANCE/ledger-service.git"
    )
    assert proj == "FINANCE"
    assert repo == "ledger-service"


def test_given_github_url_when_parsing_scm_url_then_extracts_org_and_repo() -> None:
    """Test standard GitHub repository URL extraction."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "https://github.com/my-org/checkout-api.git"
    )
    assert proj == "my-org"
    assert repo == "checkout-api"


def test_given_gitlab_nested_groups_url_when_parsing_scm_url_then_extracts_full_subgroup_project_and_repo() -> (
    None
):
    """Test GitLab nested subgroup namespace URL extraction."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "https://gitlab.com/group/subgroup/deep-team/microservice.git"
    )
    assert proj == "group/subgroup/deep-team"
    assert repo == "microservice"


def test_given_svn_multi_project_url_when_parsing_scm_url_then_extracts_project_and_repo() -> (
    None
):
    """Test SVN multi-project trunk URL extraction."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "http://svn.example.com/svn/PROJECT_X/auth-module/trunk"
    )
    assert proj == "PROJECT_X"
    assert repo == "auth-module"


def test_given_svn_standard_url_when_parsing_scm_url_then_returns_none_project_and_repo() -> (
    None
):
    """Test standard SVN repository trunk URL with no project namespace."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "http://svn.example.com/svn/legacy-monolith/trunk"
    )
    assert proj is None
    assert repo == "legacy-monolith"


def test_given_single_segment_url_when_parsing_scm_url_then_returns_none_project_and_repo() -> (
    None
):
    """Test URL with single path segment has no project."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url("http://git.local/monorepo.git")
    assert proj is None
    assert repo == "monorepo"


def test_given_empty_url_when_parsing_scm_url_then_returns_none_project_and_empty_repo() -> (
    None
):
    """Test empty URL returns (None, '')."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url("   ")
    assert proj is None
    assert repo == ""


def test_given_bracketed_invalid_ipv6_url_when_parsing_scm_url_then_gracefully_extracts_project_and_repo() -> (
    None
):
    """Test bracketed host URLs with invalid IPv6 syntax gracefully parse without raising ValueError."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "http://[git-server]/project/repo.git"
    )
    assert proj == "project"
    assert repo == "repo"

    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "https://[SERVER_NAME]/scm/PROJ/repo.git"
    )
    assert proj == "PROJ"
    assert repo == "repo"

    proj, repo = JenkinsPipelineScraper.parse_scm_url("https://[invalid-ipv6/repo.git")
    assert proj is None
    assert repo == "repo"


def test_given_bracketed_single_segment_url_when_parsing_scm_url_then_returns_none_project_and_repo() -> (
    None
):
    """Test bracketed URL with only single segment returns None project."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url("https://[GIT_SERVER]/repo.git")
    assert proj is None
    assert repo == "repo"


def test_given_bitbucket_scm_source_with_repo_owner_when_scraping_then_extracts_project_and_repository() -> (
    None
):
    """Test multibranch pipeline using BitbucketSCMSource extracts projectKey and repositorySlug."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "billing-multibranch",
                "url": "http://jenkins:8080/job/billing-multibranch/",
                "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                "disabled": False,
                "sources": [
                    {
                        "source": {
                            "_class": "com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource",
                            "projectKey": "FIN",
                            "repositorySlug": "billing-app",
                            "repoOwner": "FIN",
                            "repository": "billing-app",
                            "credentialsId": "bb-token",
                        }
                    }
                ],
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.name == "billing-multibranch"
    assert pipe.project == "FIN"
    assert pipe.repository is not None
    assert pipe.repository.name == "billing-app"
    assert pipe.repository.project == "FIN"


def test_given_git_scm_source_with_remote_url_when_scraping_then_parses_remote_for_project_and_repo() -> (
    None
):
    """Test multibranch pipeline with GitSCMSource parses remote URL into project and repository."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "cart-multibranch",
                "url": "http://jenkins:8080/job/cart-multibranch/",
                "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                "disabled": False,
                "sources": [
                    {
                        "source": {
                            "_class": "jenkins.plugins.git.GitSCMSource",
                            "remote": "https://bitbucket.corp.com/scm/ECOMM/cart-service.git",
                        }
                    }
                ],
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.project == "ECOMM"
    assert pipe.repository is not None
    assert pipe.repository.name == "cart-service"
    assert pipe.repository.project == "ECOMM"


def test_given_scripted_pipeline_with_inline_git_step_when_scraping_then_extracts_repo_and_branch() -> (
    None
):
    """Test inline script fallback extracting repository and branch from git step."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "scripted-pipeline-inline",
                "url": "http://jenkins:8080/job/scripted-pipeline-inline/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition",
                    "script": "node {\n    git url: 'https://github.com/retail-org/inventory-api.git', branch: 'release-2.0'\n}",
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.project == "retail-org"
    assert pipe.repository is not None
    assert pipe.repository.name == "inventory-api"
    assert pipe.repository.project == "retail-org"
    assert pipe.branch == "release-2.0"
    assert pipe.repository.default_branch == "release-2.0"


def test_given_scripted_pipeline_with_user_remote_configs_when_scraping_then_extracts_repo_and_branch() -> (
    None
):
    """Test inline script fallback extracting repository and branch from checkout userRemoteConfigs."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "scripted-checkout-step",
                "url": "http://jenkins:8080/job/scripted-checkout-step/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition",
                    "script": (
                        "checkout([\n"
                        "    $class: 'GitSCM',\n"
                        "    branches: [[name: '*/develop']],\n"
                        "    userRemoteConfigs: [[url: 'ssh://git@bb.internal:7999/PLATFORM/shared-kernel.git']]\n"
                        "])"
                    ),
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.project == "PLATFORM"
    assert pipe.repository is not None
    assert pipe.repository.name == "shared-kernel"
    assert pipe.repository.project == "PLATFORM"
    assert pipe.branch == "develop"
    assert pipe.repository.default_branch == "develop"


def test_given_scripted_pipeline_with_svn_locations_when_scraping_then_extracts_repo_and_default_trunk() -> (
    None
):
    """Test inline script fallback extracting Subversion remote and trunk default branch."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "scripted-svn-step",
                "url": "http://jenkins:8080/job/scripted-svn-step/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition",
                    "script": (
                        "checkout([\n"
                        "    $class: 'SubversionSCM',\n"
                        "    locations: [[remote: 'http://svn.example.com/svn/LEGACY/old-billing/trunk']]\n"
                        "])"
                    ),
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.project == "LEGACY"
    assert pipe.repository is not None
    assert pipe.repository.name == "old-billing"
    assert pipe.repository.project == "LEGACY"
    assert pipe.branch == "trunk"


def test_given_pipeline_without_repository_or_script_linkage_when_scraping_then_sets_repository_none_and_empty_project() -> (
    None
):
    """Test ops/utility pipeline without SCM produces repository=None and empty project."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "docker-cleanup-task",
                "url": "http://jenkins:8080/job/docker-cleanup-task/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": {
                    "_class": "org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition",
                    "script": "node {\n    sh 'docker system prune -af'\n}",
                },
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.name == "docker-cleanup-task"
    assert pipe.repository is None
    assert pipe.project == ""


def test_given_workflow_job_without_definition_when_config_xml_has_git_scm_then_resolves_repository_and_script_path() -> (
    None
):
    """Test workflow job with definition=None fetches config.xml and extracts Git repository and Jenkinsfile."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "payment-pipeline",
                "url": "http://jenkins:8080/job/FINANCE/job/payment-pipeline/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": None,
            }
        ]
    }
    mock_transport.get_config_xml.return_value = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.plugins.git.GitSCM">
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>https://github.com/finance/payment-service.git</url>
        </hudson.plugins.git.UserRemoteConfig>
      </userRemoteConfigs>
      <branches>
        <hudson.plugins.git.BranchSpec>
          <name>*/release/v1</name>
        </hudson.plugins.git.BranchSpec>
      </branches>
    </scm>
    <scriptPath>pipelines/Jenkinsfile</scriptPath>
  </definition>
</flow-definition>
"""

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.name == "payment-pipeline"
    assert pipe.full_path == "payment-pipeline"
    assert pipe.pipeline_type == PipelineType.DECLARATIVE
    assert pipe.file_path == "pipelines/Jenkinsfile"
    assert pipe.branch == "release/v1"
    assert pipe.repository is not None
    assert pipe.repository.name == "payment-service"
    assert pipe.repository.project == "finance"
    assert pipe.repository.url == "https://github.com/finance/payment-service.git"


def test_given_workflow_job_without_definition_when_config_xml_has_svn_scm_then_resolves_svn_repository() -> (
    None
):
    """Test workflow job with definition=None fetches config.xml and extracts SVN repository and branch."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "billing-monolith",
                "url": "http://jenkins:8080/job/CORE/job/billing-monolith/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": None,
            }
        ]
    }
    mock_transport.get_config_xml.return_value = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.scm.SubversionSCM">
      <locations>
        <hudson.scm.SubversionSCM_-ModuleLocation>
          <remote>http://svn/svn/billing-monolith/trunk</remote>
        </hudson.scm.SubversionSCM_-ModuleLocation>
      </locations>
    </scm>
    <scriptPath>Jenkinsfile</scriptPath>
  </definition>
</flow-definition>
"""

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.name == "billing-monolith"
    assert pipe.pipeline_type == PipelineType.DECLARATIVE
    assert pipe.file_path == "Jenkinsfile"
    assert pipe.branch == "trunk"
    assert pipe.repository is not None
    assert pipe.repository.name == "billing-monolith"
    assert pipe.repository.url == "http://svn/svn/billing-monolith/trunk"


def test_given_workflow_job_without_definition_when_config_xml_returns_403_then_gracefully_continues() -> (
    None
):
    """Test workflow job with definition=None gracefully continues when config.xml returns None (403 forbidden)."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "restricted-job",
                "url": "http://jenkins:8080/job/restricted-job/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": None,
            }
        ]
    }
    mock_transport.get_config_xml.return_value = None

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.name == "restricted-job"
    assert pipe.repository is None
    assert pipe.file_path is None


def test_given_workflow_job_without_definition_when_config_xml_has_malformed_xml_then_gracefully_continues() -> (
    None
):
    """Test workflow job gracefully handles malformed/corrupted config.xml without crashing."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "malformed-job",
                "url": "http://jenkins:8080/job/malformed-job/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                "definition": None,
            }
        ]
    }
    mock_transport.get_config_xml.return_value = "<<<not valid xml>>>"

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    pipe = pipelines[0]
    assert pipe.name == "malformed-job"
    assert pipe.repository is None


def test_given_svn_url_with_trunk_subpath_when_parsing_scm_url_then_preserves_repo_slug() -> (
    None
):
    """Test SVN URL with subdirectory after /trunk preserves repository slug."""
    proj, repo = JenkinsPipelineScraper.parse_scm_url(
        "http://svn.example.com/svn/FINANCE/billing-api/trunk/server/src"
    )
    assert proj == "FINANCE"
    assert repo == "billing-api"


def test_given_jenkins_client_when_fetching_config_xml_with_http_200_then_returns_decoded_xml_string() -> (
    None
):
    """Test JenkinsClient.get_config_xml with HTTP 200 returns XML payload string."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(
        200, "<flow-definition><actions/></flow-definition>"
    )

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    xml_data = client.get_config_xml("job/my-service/config.xml")

    assert xml_data is not None
    assert "<flow-definition>" in xml_data


def test_given_jenkins_client_when_fetching_config_xml_with_http_404_then_returns_none() -> (
    None
):
    """Test JenkinsClient.get_config_xml with HTTP 404 returns None."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(404, "Not Found")

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    xml_data = client.get_config_xml("job/missing-service/config.xml")

    assert xml_data is None


def test_given_path_with_trailing_whitespace_when_fetching_config_xml_then_preserves_trailing_spaces() -> (
    None
):
    """Test get_config_xml preserves trailing whitespace on relative job paths."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(200, "<project/>")

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    client.get_config_xml("job/spaced-job /")

    called_url = mock_pool.request.call_args[0][1]
    assert called_url == "http://jenkins:8080/job/spaced-job /config.xml"


def test_given_path_with_spaces_and_special_chars_when_getting_json_then_encodes_job_path_segments() -> (
    None
):
    """Test get_json properly URL-quotes path segments containing spaces and symbols."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(200, {"jobs": []})

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    client.get_json("Platform Services/Job Alpha [release]")

    called_url = mock_pool.request.call_args[0][1]
    assert (
        called_url
        == "http://jenkins:8080/job/Platform%20Services/job/Job%20Alpha%20%5Brelease%5D/api/json"
    )


def test_given_path_with_trailing_whitespace_in_segments_when_getting_json_then_preserves_encoded_spaces() -> (
    None
):
    """Test get_json preserves trailing whitespace on folder and job segments, encoding to %20."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(200, {"jobs": []})

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    client.get_json(
        "Aplicacoes/nfs-data-science/nfs-data-science-collection-mex-legacy "
    )

    called_url = mock_pool.request.call_args[0][1]
    assert called_url == (
        "http://jenkins:8080/job/Aplicacoes/job/nfs-data-science/"
        "job/nfs-data-science-collection-mex-legacy%20/api/json"
    )


def test_given_nested_folder_with_intermediate_and_trailing_whitespace_when_getting_json_then_encodes_all_segments() -> (
    None
):
    """Test get_json preserves trailing whitespace on both intermediate and terminal folder segments."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(200, {"jobs": []})

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    client.get_json("Platform /Team Alpha ")

    called_url = mock_pool.request.call_args[0][1]
    assert (
        called_url == "http://jenkins:8080/job/Platform%20/job/Team%20Alpha%20/api/json"
    )


def test_given_nested_folder_path_when_getting_json_then_formats_interleaved_job_segments() -> (
    None
):
    """Test get_json formats paths into Jenkins canonical job/ hierarchy and prevents duplication."""
    mock_pool = MagicMock(spec=urllib3.PoolManager)
    mock_pool.request.return_value = _make_http_response(200, {"jobs": []})

    client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)
    client.get_json("job/folder1/job/folder2/subfolder3")

    called_url = mock_pool.request.call_args[0][1]
    assert (
        called_url
        == "http://jenkins:8080/job/folder1/job/folder2/job/subfolder3/api/json"
    )


def test_given_subfolder_returning_http_500_when_traversing_then_logs_warning_and_continues_other_folders(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test subfolders failing with ScraperError are skipped without aborting remaining folders."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"

    root_payload = {
        "jobs": [
            {
                "name": "broken-folder",
                "url": "http://jenkins:8080/job/broken-folder/",
                "_class": "com.cloudbees.hudson.plugins.folder.Folder",
            },
            {
                "name": "healthy-folder",
                "url": "http://jenkins:8080/job/healthy-folder/",
                "_class": "com.cloudbees.hudson.plugins.folder.Folder",
            },
        ]
    }
    healthy_folder_payload = {
        "jobs": [
            {
                "name": "healthy-job",
                "url": "http://jenkins:8080/job/healthy-folder/job/healthy-job/",
                "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
            }
        ]
    }

    def _mock_get_json(path: str, tree: str | None = None) -> dict[str, Any]:
        if path == "":
            return root_payload
        if path == "broken-folder":
            raise ScraperError("Jenkins 500 Server Error: corrupted view")
        if path == "healthy-folder":
            return healthy_folder_payload
        return {}

    mock_transport.get_json.side_effect = _mock_get_json

    scraper = JenkinsPipelineScraper(client=mock_transport, tree_depth=3)
    with caplog.at_level("WARNING"):
        pipelines = scraper.scrape()

    assert len(pipelines) == 1
    assert pipelines[0].name == "healthy-job"
    assert "Skipping folder 'broken-folder' due to error" in caplog.text


def test_given_root_folder_returning_http_500_when_traversing_then_raises_scraper_error() -> (
    None
):
    """Test ScraperError at root level (current_depth == 1) is not swallowed."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.side_effect = ScraperError("Jenkins 500 Root Failure")

    scraper = JenkinsPipelineScraper(client=mock_transport, tree_depth=3)
    with pytest.raises(ScraperError, match="Jenkins 500 Root Failure"):
        scraper.scrape()


def test_given_job_name_with_whitespace_when_scraping_then_preserves_exact_job_name() -> (
    None
):
    """Test job names preserve leading and trailing whitespace without trimming."""
    mock_transport = MagicMock(spec=JenkinsTransport)
    mock_transport.base_url = "http://jenkins:8080"
    mock_transport.get_json.return_value = {
        "jobs": [
            {
                "name": "  spaced-job-name  ",
                "url": "http://jenkins:8080/job/spaced-job-name/",
                "_class": "hudson.model.FreeStyleProject",
            }
        ]
    }

    scraper = JenkinsPipelineScraper(client=mock_transport)
    pipelines = scraper.scrape()

    assert len(pipelines) == 1
    assert pipelines[0].name == "  spaced-job-name  "


class FakeJenkinsTransport:
    """Lightweight typed stub satisfying JenkinsTransport for offline DI tests."""

    def __init__(
        self,
        json_payloads: dict[str, dict[str, Any]] | None = None,
        config_xmls: dict[str, str | None] | None = None,
        config_error: Exception | None = None,
        base_url: str = "http://jenkins:8080",
    ) -> None:
        self.base_url = base_url
        self._json_payloads = json_payloads or {}
        self._config_xmls = config_xmls or {}
        self._config_error = config_error
        self._lock = threading.Lock()
        self.config_xml_calls: list[str] = []

    def get_json(self, path: str, tree: str | None = None) -> dict[str, Any]:
        return self._json_payloads.get(path, {"jobs": []})

    def get_config_xml(self, path: str) -> str | None:
        with self._lock:
            self.config_xml_calls.append(path)
        if self._config_error is not None:
            raise self._config_error
        return self._config_xmls.get(path)


class TestJenkinsClient:
    """Unit tests for JenkinsClient thread safety and crumb handling."""

    def test_given_concurrent_config_xml_requests_when_crumb_issuer_is_enabled_then_fetches_crumb_once_safely(
        self,
    ) -> None:
        """Verify concurrent get_config_xml calls synchronize CSRF crumb resolution."""
        crumb_calls = 0
        crumb_lock = threading.Lock()

        def _fake_request(
            method: str, url: str, headers: dict[str, str] | None = None
        ) -> MagicMock:
            nonlocal crumb_calls
            if url.endswith("/crumbIssuer/api/json"):
                with crumb_lock:
                    crumb_calls += 1
                return _make_http_response(
                    200,
                    {"crumbRequestField": "Jenkins-Crumb", "crumb": "crumb-token-123"},
                )
            assert headers is not None
            assert headers.get("Jenkins-Crumb") == "crumb-token-123"
            return _make_http_response(200, "<flow-definition/>")

        mock_pool = MagicMock(spec=urllib3.PoolManager)
        mock_pool.request.side_effect = _fake_request
        client = JenkinsClient("http://jenkins:8080", pool_manager=mock_pool)

        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [
                executor.submit(client.get_config_xml, f"job/app-{idx}")
                for idx in range(8)
            ]
            results = [f.result() for f in futures]

        assert crumb_calls == 1
        assert len(results) == 8
        assert all(xml == "<flow-definition/>" for xml in results)


class TestJenkinsPipelineScraper:
    """Unit tests for config.xml-primary multibranch extraction, fallback, and concurrency."""

    def test_given_multibranch_job_with_incomplete_tree_sources_and_bitbucket_config_xml_when_scraping_then_extracts_repo_url_and_script_path(
        self,
    ) -> None:
        """Verify BitbucketSCMSource config.xml populates repo, constructed URL, and scriptPath."""
        job_url = "http://jenkins:8080/job/my-org/job/ci/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "ci",
                            "url": job_url,
                            "color": "blue",
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                            "disabled": False,
                            "sources": [
                                {
                                    "source": {
                                        "_class": "com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource"
                                    }
                                }
                            ],
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<?xml version='1.1' encoding='UTF-8'?>
<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources class="jenkins.branch.MultiBranchProject$BranchSourceList">
    <data>
      <jenkins.branch.BranchSource>
        <source class="com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource">
          <serverUrl>https://bitbucket.org/</serverUrl>
          <repoOwner>my-org</repoOwner>
          <repository>my-repo</repository>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
  <factory class="org.jenkinsci.plugins.workflow.multibranch.WorkflowBranchProjectFactory">
    <scriptPath>.cicd/Jenkinsfile/ci</scriptPath>
  </factory>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.name == "ci"
        assert pipe.full_path == "ci"
        assert pipe.platform == "jenkins"
        assert pipe.pipeline_type == PipelineType.MULTIBRANCH
        assert pipe.project == ""
        assert pipe.file_path == ".cicd/Jenkinsfile/ci"
        assert pipe.branch is None
        assert pipe.repository is not None
        assert pipe.repository.name == "my-repo"
        assert pipe.repository.project is None
        assert pipe.repository.url == "https://bitbucket.org/my-org/my-repo"
        assert pipe.repository.default_branch is None

    def test_given_multibranch_job_with_bitbucket_config_xml_without_server_url_when_scraping_then_extracts_project_and_repo_with_empty_url(
        self,
    ) -> None:
        """Verify BitbucketSCMSource without serverUrl preserves project/repo without fabricating URL."""
        job_url = "http://jenkins:8080/job/security/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "security",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                            "sources": [
                                {
                                    "source": {
                                        "_class": "com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource"
                                    }
                                }
                            ],
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources>
    <data>
      <jenkins.branch.BranchSource>
        <source class="com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource">
          <repoOwner>FIN</repoOwner>
          <repository>ledger-api</repository>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.MULTIBRANCH
        assert pipe.project == "FIN"
        assert pipe.file_path is None
        assert pipe.repository is not None
        assert pipe.repository.name == "ledger-api"
        assert pipe.repository.project == "FIN"
        assert pipe.repository.url == ""

    def test_given_multibranch_job_with_github_config_xml_when_scraping_then_extracts_repository_url_and_script_path(
        self,
    ) -> None:
        """Verify GitHubSCMSource config.xml extracts repositoryUrl, owner, repo, and scriptPath."""
        job_url = "http://jenkins:8080/job/gh-service/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "gh-service",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                            "sources": [],
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources>
    <data>
      <jenkins.branch.BranchSource>
        <source class="org.jenkinsci.plugins.github_branch_source.GitHubSCMSource">
          <repoOwner>acme-corp</repoOwner>
          <repository>orders-service</repository>
          <repositoryUrl>https://github.com/acme-corp/orders-service</repositoryUrl>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
  <factory class="org.jenkinsci.plugins.workflow.multibranch.WorkflowBranchProjectFactory">
    <scriptPath>Jenkinsfile.prod</scriptPath>
  </factory>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.MULTIBRANCH
        assert pipe.project == "acme-corp"
        assert pipe.file_path == "Jenkinsfile.prod"
        assert pipe.repository is not None
        assert pipe.repository.name == "orders-service"
        assert pipe.repository.project == "acme-corp"
        assert pipe.repository.url == "https://github.com/acme-corp/orders-service"

    def test_given_multibranch_job_with_git_config_xml_when_scraping_then_extracts_remote_repo_and_script_path(
        self,
    ) -> None:
        """Verify GitSCMSource config.xml parses remote URL and factory scriptPath."""
        job_url = "http://jenkins:8080/job/git-multi/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "git-multi",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources>
    <data>
      <jenkins.branch.BranchSource>
        <source class="jenkins.plugins.git.GitSCMSource">
          <remote>git@github.com:platform/auth-gateway.git</remote>
          <credentialsId>ssh-key</credentialsId>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
  <factory class="org.jenkinsci.plugins.workflow.multibranch.WorkflowBranchProjectFactory">
    <scriptPath>ci/Jenkinsfile</scriptPath>
  </factory>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.MULTIBRANCH
        assert pipe.project == "platform"
        assert pipe.file_path == "ci/Jenkinsfile"
        assert pipe.repository is not None
        assert pipe.repository.name == "auth-gateway"
        assert pipe.repository.project == "platform"
        assert pipe.repository.url == "git@github.com:platform/auth-gateway.git"

    def test_given_multibranch_job_with_svn_config_xml_when_scraping_then_extracts_remote_base_and_script_path(
        self,
    ) -> None:
        """Verify SubversionSCMSource config.xml extracts remoteBase and factory scriptPath."""
        job_url = "http://jenkins:8080/job/svn-multi/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "svn-multi",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources>
    <data>
      <jenkins.branch.BranchSource>
        <source class="jenkins.scm.impl.subversion.SubversionSCMSource">
          <remoteBase>http://svn.example.com/svn/CORE/legacy-erp</remoteBase>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
  <factory class="org.jenkinsci.plugins.workflow.multibranch.WorkflowBranchProjectFactory">
    <scriptPath>Jenkinsfile</scriptPath>
  </factory>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.MULTIBRANCH
        assert pipe.project == "CORE"
        assert pipe.file_path == "Jenkinsfile"
        assert pipe.repository is not None
        assert pipe.repository.name == "legacy-erp"
        assert pipe.repository.project == "CORE"
        assert pipe.repository.url == "http://svn.example.com/svn/CORE/legacy-erp"

    def test_given_multibranch_job_with_nested_traits_in_config_xml_when_scraping_then_reads_direct_source_fields_only(
        self,
    ) -> None:
        """Verify nested trait tags do not override direct child fields on <source>."""
        job_url = "http://jenkins:8080/job/traits-job/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "traits-job",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources>
    <data>
      <jenkins.branch.BranchSource>
        <source class="com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource">
          <traits>
            <custom.Trait>
              <remote>https://wrong.example.com/wrong/repo.git</remote>
              <repository>wrong-repo</repository>
            </custom.Trait>
          </traits>
          <serverUrl>https://bitbucket.org</serverUrl>
          <repoOwner>real-org</repoOwner>
          <repository>real-repo</repository>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.project == ""
        assert pipe.repository is not None
        assert pipe.repository.project is None
        assert pipe.repository.name == "real-repo"
        assert pipe.repository.url == "https://bitbucket.org/real-org/real-repo"

    def test_given_workflow_job_with_partial_tree_definition_and_complete_config_xml_when_scraping_then_prefers_config_xml_metadata(
        self,
    ) -> None:
        """Verify config.xml takes precedence over partial Tree API definition."""
        job_url = "http://jenkins:8080/job/deploy-job/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "deploy-job",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                            "definition": {
                                "_class": "org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition",
                                "scriptPath": "OldJenkinsfile",
                            },
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.plugins.git.GitSCM">
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>https://github.com/ops/deploy-scripts.git</url>
        </hudson.plugins.git.UserRemoteConfig>
      </userRemoteConfigs>
      <branches>
        <hudson.plugins.git.BranchSpec>
          <name>*/main</name>
        </hudson.plugins.git.BranchSpec>
      </branches>
    </scm>
    <scriptPath>deploy/Jenkinsfile</scriptPath>
  </definition>
</flow-definition>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.DECLARATIVE
        assert pipe.file_path == "deploy/Jenkinsfile"
        assert pipe.branch == "main"
        assert pipe.repository is not None
        assert pipe.repository.name == "deploy-scripts"
        assert pipe.repository.project == "ops"
        assert pipe.repository.url == "https://github.com/ops/deploy-scripts.git"

    def test_given_multiple_leaf_jobs_and_max_workers_when_scraping_then_fetches_config_xml_concurrently_and_preserves_order(
        self,
    ) -> None:
        """Verify bounded concurrency fetches all leaf config.xml files and preserves job order."""
        jobs = []
        config_xmls: dict[str, str | None] = {}
        for idx in range(5):
            url = f"http://jenkins:8080/job/service-{idx}/"
            jobs.append(
                {
                    "name": f"service-{idx}",
                    "url": url,
                    "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                }
            )
            config_xmls[
                url
            ] = f"""<org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>
  <sources>
    <data>
      <jenkins.branch.BranchSource>
        <source class="com.cloudbees.jenkins.plugins.bitbucket.BitbucketSCMSource">
          <serverUrl>https://bitbucket.org</serverUrl>
          <repoOwner>org</repoOwner>
          <repository>repo-{idx}</repository>
        </source>
      </jenkins.branch.BranchSource>
    </data>
  </sources>
</org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject>"""

        transport = FakeJenkinsTransport(
            json_payloads={"": {"jobs": jobs}},
            config_xmls=config_xmls,
        )

        scraper = JenkinsPipelineScraper(client=transport, max_workers=4)
        pipelines = scraper.scrape()

        assert [p.name for p in pipelines] == [f"service-{idx}" for idx in range(5)]
        assert [p.repository.name if p.repository else None for p in pipelines] == [
            f"repo-{idx}" for idx in range(5)
        ]
        assert len(transport.config_xml_calls) == 5

    def test_given_multibranch_job_when_config_xml_returns_none_then_falls_back_to_tree_api_sources_and_factory_script_path(
        self,
    ) -> None:
        """Verify 403/None config.xml gracefully falls back to Tree API sources and factory scriptPath."""
        job_url = "http://jenkins:8080/job/restricted-mb/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "restricted-mb",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                            "factory": {"scriptPath": "pipelines/Jenkinsfile"},
                            "sources": [
                                {
                                    "source": {
                                        "_class": "org.jenkinsci.plugins.github_branch_source.GitHubSCMSource",
                                        "repoOwner": "fallback-org",
                                        "repository": "fallback-repo",
                                        "repositoryUrl": "https://github.com/fallback-org/fallback-repo",
                                    }
                                }
                            ],
                        }
                    ]
                }
            },
            config_xmls={job_url: None},
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.MULTIBRANCH
        assert pipe.file_path == "pipelines/Jenkinsfile"
        assert pipe.project == "fallback-org"
        assert pipe.repository is not None
        assert pipe.repository.name == "fallback-repo"
        assert pipe.repository.url == "https://github.com/fallback-org/fallback-repo"

    def test_given_multibranch_job_when_config_xml_is_malformed_then_falls_back_to_tree_api_sources(
        self,
    ) -> None:
        """Verify malformed config.xml falls back to Tree API sources without crashing."""
        job_url = "http://jenkins:8080/job/bad-xml-mb/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "bad-xml-mb",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                            "sources": [
                                {
                                    "source": {
                                        "_class": "jenkins.plugins.git.GitSCMSource",
                                        "remote": "https://github.com/team/resilient-app.git",
                                    }
                                }
                            ],
                        }
                    ]
                }
            },
            config_xmls={job_url: "<<<malformed xml>>>"},
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.repository is not None
        assert pipe.repository.project == "team"
        assert pipe.repository.name == "resilient-app"
        assert pipe.repository.url == "https://github.com/team/resilient-app.git"

    def test_given_multibranch_job_when_config_xml_raises_exception_then_falls_back_to_tree_api_sources(
        self,
    ) -> None:
        """Verify transport error during config.xml fetch falls back to Tree API sources."""
        job_url = "http://jenkins:8080/job/error-xml-mb/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "error-xml-mb",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                            "sources": [
                                {
                                    "source": {
                                        "_class": "jenkins.plugins.git.GitSCMSource",
                                        "remote": "https://github.com/team/backup-app.git",
                                    }
                                }
                            ],
                        }
                    ]
                }
            },
            config_error=RuntimeError("Unexpected transport failure"),
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.repository is not None
        assert pipe.repository.project == "team"
        assert pipe.repository.name == "backup-app"
        assert pipe.repository.url == "https://github.com/team/backup-app.git"

    @pytest.mark.parametrize(
        "invalid_max_workers",
        [
            pytest.param(0, id="zero"),
            pytest.param(-1, id="negative-one"),
            pytest.param(-10, id="negative-ten"),
        ],
    )
    def test_given_invalid_max_workers_when_initializing_scraper_then_raises_value_error(
        self, invalid_max_workers: int
    ) -> None:
        """Verify max_workers < 1 raises ValueError."""
        transport = FakeJenkinsTransport()
        with pytest.raises(ValueError, match="Max workers must be at least 1"):
            JenkinsPipelineScraper(client=transport, max_workers=invalid_max_workers)

    def test_given_scripted_pipeline_with_multiline_user_remote_configs_and_dot_git_url_when_scraping_then_extracts_real_repo_without_groovy_code(
        self,
    ) -> None:
        """Verify multi-line userRemoteConfigs with .git URL extracts real repo, not Groovy code."""
        job_url = "http://jenkins:8080/job/Infraestrutura/job/streamer/job/dev/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "dev",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition">
    <script>
      checkout([
        $class: 'GitSCM',
        branches: [
          [name: '*/main']
        ],
        submoduleCfg: [],
        userRemoteConfigs: [
          [credentialsId: 'bitbucket-key',
           url: 'git@ssh.bitbucket.org:naturapay/cicd.git'
          ]
        ]
      ])
      wrap([$class: 'BuildUser']) {
        sh 'echo ok'
      }
    </script>
  </definition>
</flow-definition>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.SCRIPTED
        assert pipe.project == ""
        assert pipe.branch == "main"
        assert pipe.repository is not None
        assert pipe.repository.project is None
        assert pipe.repository.name == "cicd"
        assert pipe.repository.url == "git@ssh.bitbucket.org:naturapay/cicd.git"

    def test_given_scripted_pipeline_with_dot_git_string_and_no_git_step_when_scraping_then_does_not_false_match_groovy_after_dot_git(
        self,
    ) -> None:
        """Verify a .git string literal outside a git step does not false-match trailing Groovy."""
        job_url = "http://jenkins:8080/job/ops-script/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "ops-script",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition">
    <script>
      def label = 'mirror-repo.git'
      wrap([$class: 'BuildUser']) {
        echo label
      }
    </script>
  </definition>
</flow-definition>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.SCRIPTED
        assert pipe.repository is None

    def test_given_scripted_pipeline_with_multiline_svn_locations_when_scraping_then_extracts_svn_repo_and_branch(
        self,
    ) -> None:
        """Verify multi-line SubversionSCM locations block extracts repository and trunk branch."""
        job_url = "http://jenkins:8080/job/svn-script/"
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "svn-script",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                        }
                    ]
                }
            },
            config_xmls={
                job_url: """<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition">
    <script>
      checkout([
        $class: 'SubversionSCM',
        locations: [
          [remote: 'http://svn.example.com/svn/CORE/app/trunk']
        ]
      ])
    </script>
  </definition>
</flow-definition>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.pipeline_type == PipelineType.SCRIPTED
        assert pipe.project == "CORE"
        assert pipe.branch == "trunk"
        assert pipe.repository is not None
        assert pipe.repository.project == "CORE"
        assert pipe.repository.name == "app"
        assert pipe.repository.url == "http://svn.example.com/svn/CORE/app/trunk"

    def test_given_bitbucket_cloud_urls_when_parsing_scm_url_then_returns_none_project_and_repo(
        self,
    ) -> None:
        """Verify Bitbucket Cloud URLs do not treat the workspace slug as a Bitbucket project."""
        urls = [
            (
                "git@ssh.bitbucket.org:my-workspace/terraform-module-sqs-amz.git",
                "terraform-module-sqs-amz",
            ),
            ("git@bitbucket.org:my-workspace/billing-api.git", "billing-api"),
            ("https://bitbucket.org/my-workspace/billing-api.git", "billing-api"),
            (
                "ssh://git@altssh.bitbucket.org:443/my-workspace/orders-svc.git",
                "orders-svc",
            ),
        ]
        for url, expected_repo in urls:
            proj, repo = JenkinsPipelineScraper.parse_scm_url(url)
            assert proj is None, f"Expected None project for {url}, got {proj!r}"
            assert repo == expected_repo

    def test_given_bitbucket_cloud_job_in_jenkins_folder_when_scraping_then_leaves_project_blank_without_folder_fallback(
        self,
    ) -> None:
        """Verify Bitbucket Cloud job inside a Jenkins folder keeps project blank instead of using workspace or folder."""
        job_url = (
            "http://jenkins:8080/job/Terraform-Modules/job/terraform-module-sqs-amz/"
        )
        transport = FakeJenkinsTransport(
            json_payloads={
                "": {
                    "jobs": [
                        {
                            "name": "Terraform-Modules",
                            "url": "http://jenkins:8080/job/Terraform-Modules/",
                            "_class": "com.cloudbees.hudson.plugins.folder.Folder",
                        }
                    ]
                },
                "Terraform-Modules": {
                    "jobs": [
                        {
                            "name": "terraform-module-sqs-amz",
                            "url": job_url,
                            "_class": "org.jenkinsci.plugins.workflow.job.WorkflowJob",
                        }
                    ]
                },
            },
            config_xmls={
                job_url: """<flow-definition>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition">
    <scm class="hudson.plugins.git.GitSCM">
      <userRemoteConfigs>
        <hudson.plugins.git.UserRemoteConfig>
          <url>git@ssh.bitbucket.org:my-workspace/terraform-module-sqs-amz.git</url>
        </hudson.plugins.git.UserRemoteConfig>
      </userRemoteConfigs>
    </scm>
    <scriptPath>Jenkinsfile</scriptPath>
  </definition>
</flow-definition>"""
            },
        )

        scraper = JenkinsPipelineScraper(client=transport)
        pipelines = scraper.scrape()

        assert len(pipelines) == 1
        pipe = pipelines[0]
        assert pipe.full_path == "Terraform-Modules/terraform-module-sqs-amz"
        assert pipe.project == ""
        assert pipe.repository is not None
        assert pipe.repository.project is None
        assert pipe.repository.name == "terraform-module-sqs-amz"
        assert (
            pipe.repository.url
            == "git@ssh.bitbucket.org:my-workspace/terraform-module-sqs-amz.git"
        )


class TestJenkinsScraperProvider:
    """Unit tests for JenkinsScraperProvider CLI configuration."""

    def test_given_cli_args_with_max_workers_when_creating_jenkins_scraper_then_configures_max_workers(
        self,
    ) -> None:
        """Verify --max-workers CLI option is wired into JenkinsPipelineScraper."""
        provider = JenkinsScraperProvider()
        parser = argparse.ArgumentParser()
        provider.configure_parser(parser)

        args = parser.parse_args(
            ["--url", "http://jenkins:8080", "--max-workers", "12"]
        )
        scraper = provider.create_scraper(args)

        assert isinstance(scraper, JenkinsPipelineScraper)
        assert scraper.max_workers == 12
