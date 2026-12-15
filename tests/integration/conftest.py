"""Shared pytest fixtures and utilities for integration tests."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Generator
from typing import Any

import pytest

from gh_migration_inventory_manager import BasicAuthenticator


def _is_docker_available() -> bool:
    """Check if Docker command line and daemon are available."""
    if not shutil.which("docker"):
        return False
    try:
        res = subprocess.run(  # nosec B603 B607
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


@pytest.fixture(scope="module")
def svn_server() -> Generator[dict[str, Any], None, None]:
    """Pytest module-scoped fixture spinning up an SVN server Docker container."""
    if not _is_docker_available():
        pytest.skip("Docker is not available; skipping live SVN integration tests.")

    # 1. Run elleflorio/svn-server with ephemeral ports
    run_cmd = [
        "docker",
        "run",
        "-d",
        "--rm",
        "-p",
        "0:80",
        "-p",
        "0:3690",
        "elleflorio/svn-server:latest",
    ]
    container_id: str | None = None
    try:
        proc = subprocess.run(run_cmd, capture_output=True, text=True, check=True)  # nosec B603
        container_id = proc.stdout.strip()
    except subprocess.CalledProcessError as e:
        pytest.skip(f"Failed to start SVN container: {e.stderr}")

    if not container_id:
        pytest.skip("Failed to start SVN container: container ID is empty.")

    try:
        # 2. Resolve mapped HTTP port
        port_proc = subprocess.run(  # nosec B603
            ["docker", "port", container_id, "80/tcp"],
            capture_output=True,
            text=True,
            check=True,
        )
        # Output format: 0.0.0.0:49153 or :::49153
        port_line = port_proc.stdout.strip().splitlines()[0]
        host_port = int(port_line.split(":")[-1])
        base_url = f"http://127.0.0.1:{host_port}/svn"

        # 3. Wait for SVN server HTTP port to be ready
        ready = False
        for _ in range(30):
            try:
                req = urllib.request.Request(base_url)
                with urllib.request.urlopen(req, timeout=2) as resp:  # nosec B310
                    if resp.status in (200, 401):
                        ready = True
                        break
            except urllib.error.HTTPError as e:
                if e.code in (200, 401):
                    ready = True
                    break
                time.sleep(0.5)
            except (urllib.error.URLError, TimeoutError, OSError):
                time.sleep(0.5)

        if not ready:
            pytest.fail("Timed out waiting for SVN Docker container to start.")

        # 4. Configure Basic Auth credentials
        username = "svnuser"
        password = "svnpass"
        subprocess.run(  # nosec B603
            [
                "docker",
                "exec",
                container_id,
                "htpasswd",
                "-b",
                "/etc/subversion/passwd",
                username,
                password,
            ],
            check=True,
            capture_output=True,
        )

        # 5. Seed standard layout repository (Java project)
        subprocess.run(  # nosec B603
            [
                "docker",
                "exec",
                container_id,
                "svnadmin",
                "create",
                "/home/svn/standard-app",
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(  # nosec B603
            [
                "docker",
                "exec",
                container_id,
                "svn",
                "mkdir",
                "-m",
                "Init standard layout",
                "file:///home/svn/standard-app/trunk",
                "file:///home/svn/standard-app/branches",
                "file:///home/svn/standard-app/tags",
            ],
            check=True,
            capture_output=True,
        )
        seed_standard_script = (
            "mkdir -p /tmp/std-src && "
            "echo '<project><modelVersion>4.0.0</modelVersion></project>' "
            "> /tmp/std-src/pom.xml && "
            "echo 'public class App {}' > /tmp/std-src/App.java && "
            "svn import /tmp/std-src file:///home/svn/standard-app/trunk "
            "-m 'Add Java source' && "
            "rm -rf /tmp/std-src"
        )
        subprocess.run(  # nosec B603
            ["docker", "exec", container_id, "sh", "-c", seed_standard_script],
            check=True,
            capture_output=True,
        )

        # 6. Seed multi-project repository (Python & TypeScript)
        subprocess.run(  # nosec B603
            [
                "docker",
                "exec",
                container_id,
                "svnadmin",
                "create",
                "/home/svn/multi-app",
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(  # nosec B603
            [
                "docker",
                "exec",
                container_id,
                "svn",
                "mkdir",
                "-m",
                "Init multi project layout",
                "file:///home/svn/multi-app/auth-service",
                "file:///home/svn/multi-app/auth-service/trunk",
                "file:///home/svn/multi-app/billing-service",
                "file:///home/svn/multi-app/billing-service/trunk",
            ],
            check=True,
            capture_output=True,
        )
        seed_multi_script = (
            "mkdir -p /tmp/auth-src /tmp/billing-src && "
            "echo 'flask>=3.0.0' > /tmp/auth-src/requirements.txt && "
            'echo \'{"name": "billing"}\' > /tmp/billing-src/package.json && '
            "echo '{\"compilerOptions\": {}}' > /tmp/billing-src/tsconfig.json && "
            "svn import /tmp/auth-src "
            "file:///home/svn/multi-app/auth-service/trunk -m 'Add auth files' && "
            "svn import /tmp/billing-src "
            "file:///home/svn/multi-app/billing-service/trunk "
            "-m 'Add billing files' && "
            "rm -rf /tmp/auth-src /tmp/billing-src"
        )
        subprocess.run(  # nosec B603
            ["docker", "exec", container_id, "sh", "-c", seed_multi_script],
            check=True,
            capture_output=True,
        )

        # 7. Seed flat repository (Bash & Terraform scripts)
        subprocess.run(  # nosec B603
            [
                "docker",
                "exec",
                container_id,
                "svnadmin",
                "create",
                "/home/svn/flat-app",
            ],
            check=True,
            capture_output=True,
        )
        seed_flat_script = (
            "mkdir -p /tmp/flat-src && "
            "echo '#!/bin/bash\necho deploy' > /tmp/flat-src/deploy.sh && "
            "echo 'terraform {}' > /tmp/flat-src/main.tf && "
            "svn import /tmp/flat-src file:///home/svn/flat-app "
            "-m 'Add flat scripts' && "
            "rm -rf /tmp/flat-src"
        )
        subprocess.run(  # nosec B603
            ["docker", "exec", container_id, "sh", "-c", seed_flat_script],
            check=True,
            capture_output=True,
        )

        # 8. Seed authz configuration for team topology discovery
        authz_content = (
            "[groups]\n"
            "core-devs = alice, bob, charlie\n"
            "ops = dave, eve\n"
            "leads = alice, dave\n"
            "admins = frank\n\n"
            "[/]\n"
            "@admins = rw\n"
            "* = r\n\n"
            "[/standard-app/trunk]\n"
            "@core-devs = rw\n"
            "@leads = rw\n\n"
            "[/standard-app/tags]\n"
            "@leads = rw\n"
            "* = r\n\n"
            "[/multi-app/auth-service/trunk]\n"
            "@core-devs = rw\n\n"
            "[/multi-app/billing-service]\n"
            "@ops = rw\n"
            "* =\n"
        )
        seed_authz_cmd = (
            f"cat << 'EOF' > /tmp/authz\n{authz_content}\nEOF\n"
            "svn import /tmp/authz file:///home/svn/standard-app/trunk/authz "
            "-m 'Add authz rules' && "
            "cp /tmp/authz /etc/subversion/subversion-access.file && "
            "rm -f /tmp/authz"
        )
        subprocess.run(  # nosec B603
            ["docker", "exec", container_id, "sh", "-c", seed_authz_cmd],
            check=True,
            capture_output=True,
        )

        import tempfile

        host_authz = tempfile.NamedTemporaryFile("w+", delete=False, suffix=".conf")
        host_authz.write(authz_content)
        host_authz.flush()
        host_authz.close()

        yield {
            "url": base_url,
            "username": username,
            "password": password,
            "container_id": container_id,
            "authz_url": f"{base_url}/standard-app/trunk/authz",
            "authz_path": host_authz.name,
            "authz_content": authz_content,
        }

    finally:
        if container_id is not None:
            subprocess.run(  # nosec B603
                ["docker", "rm", "-f", container_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        try:
            import os

            if "host_authz" in locals() and os.path.exists(host_authz.name):
                os.remove(host_authz.name)
        except Exception:
            pass


@pytest.fixture(scope="module")
def svn_auth(svn_server: dict[str, Any]) -> BasicAuthenticator:
    """Fixture providing BasicAuthenticator configured for test SVN server."""
    return BasicAuthenticator(svn_server["username"], svn_server["password"])


@pytest.fixture(scope="module")
def jenkins_server() -> Generator[dict[str, Any], None, None]:
    """Pytest module-scoped fixture spinning up a Jenkins Docker container."""
    if not _is_docker_available():
        pytest.skip("Docker is not available; skipping live Jenkins integration tests.")

    # Image available locally
    image = "test-jenkins:latest"
    run_cmd = [
        "docker",
        "run",
        "-d",
        "--rm",
        "-p",
        "0:8080",
        "-e",
        "CASC_JENKINS_CONFIG=",
        "-e",
        "JAVA_OPTS=-Djenkins.install.runSetupWizard=false -Dhudson.security.csrf.GlobalCrumbIssuerConfiguration.DISABLE_CSRF_PROTECTION=true",
        image,
    ]
    container_id: str | None = None
    try:
        proc = subprocess.run(run_cmd, capture_output=True, text=True, check=True)  # nosec B603
        container_id = proc.stdout.strip()
    except subprocess.CalledProcessError as e:
        pytest.skip(f"Failed to start Jenkins container: {e.stderr}")

    if not container_id:
        pytest.skip("Failed to start Jenkins container: container ID is empty.")

    try:
        port_proc = subprocess.run(  # nosec B603
            ["docker", "port", container_id, "8080/tcp"],
            capture_output=True,
            text=True,
            check=True,
        )
        port_line = port_proc.stdout.strip().splitlines()[0]
        host_port = int(port_line.split(":")[-1])
        base_url = f"http://127.0.0.1:{host_port}"

        # Wait for Jenkins API to be ready
        ready = False
        for _ in range(60):
            try:
                req = urllib.request.Request(f"{base_url}/api/json")
                with urllib.request.urlopen(req, timeout=2) as resp:  # nosec B310
                    if resp.status == 200:
                        ready = True
                        break
            except (
                urllib.error.HTTPError,
                urllib.error.URLError,
                TimeoutError,
                OSError,
            ):
                time.sleep(1)

        if not ready:
            pytest.fail("Timed out waiting for Jenkins Docker container to start.")

        # Seed test jobs into Jenkins
        # 1. Freestyle Job
        freestyle_xml = """<?xml version='1.1' encoding='UTF-8'?>
<project>
  <description>Sample integration test freestyle job</description>
  <scm class="hudson.scm.NullSCM"/>
</project>"""
        req_f = urllib.request.Request(
            f"{base_url}/createItem?name=sample-freestyle-job",
            data=freestyle_xml.encode("utf-8"),
            headers={"Content-Type": "application/xml"},
        )
        try:
            with urllib.request.urlopen(req_f, timeout=5):  # nosec B310
                pass
        except Exception:
            pass

        # 2. Pipeline Job (declarative / workflow job)
        pipeline_xml = """<?xml version='1.1' encoding='UTF-8'?>
<flow-definition plugin="workflow-job">
  <description>Sample integration test pipeline job</description>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition" plugin="workflow-cps">
    <script>pipeline { agent any; stages { stage('Build') { steps { echo 'Building...' } } } }</script>
    <sandbox>true</sandbox>
  </definition>
</flow-definition>"""
        req_p = urllib.request.Request(
            f"{base_url}/createItem?name=sample-pipeline-job",
            data=pipeline_xml.encode("utf-8"),
            headers={"Content-Type": "application/xml"},
        )
        try:
            with urllib.request.urlopen(req_p, timeout=5):  # nosec B310
                pass
        except Exception:
            pass

        # Trigger a build on sample-pipeline-job so lastBuild is populated
        req_b = urllib.request.Request(
            f"{base_url}/job/sample-pipeline-job/build",
            data=b"",
        )
        try:
            with urllib.request.urlopen(req_b, timeout=5):  # nosec B310
                pass
            time.sleep(3)
        except Exception:
            pass

        yield {
            "base_url": base_url,
            "container_id": container_id,
        }
    finally:
        if container_id is not None:
            subprocess.run(  # nosec B603
                ["docker", "rm", "-f", container_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )


@pytest.fixture(scope="module")
def bitbucket_server() -> Generator[dict[str, Any], None, None]:
    """Pytest module-scoped fixture spinning up a seeded Bitbucket Docker container."""
    if not _is_docker_available():
        pytest.skip(
            "Docker is not available; skipping live Bitbucket integration tests."
        )

    image = "test-bitbucket:latest"
    check_img = subprocess.run(  # nosec B603
        ["docker", "image", "inspect", image],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if check_img.returncode != 0:
        pytest.skip(
            f"Required Docker image '{image}' is not available locally; "
            "skipping live Bitbucket integration tests."
        )

    run_cmd = [
        "docker",
        "run",
        "-d",
        "--rm",
        "-p",
        "0:7990",
        image,
    ]
    container_id: str | None = None
    try:
        proc = subprocess.run(run_cmd, capture_output=True, text=True, check=True)  # nosec B603
        container_id = proc.stdout.strip()
    except subprocess.CalledProcessError as e:
        pytest.skip(f"Failed to start Bitbucket container: {e.stderr}")

    if not container_id:
        pytest.skip("Failed to start Bitbucket container: container ID is empty.")

    try:
        port_proc = subprocess.run(  # nosec B603
            ["docker", "port", container_id, "7990/tcp"],
            capture_output=True,
            text=True,
            check=True,
        )
        port_line = port_proc.stdout.strip().splitlines()[0]
        host_port = int(port_line.split(":")[-1])
        base_url = f"http://127.0.0.1:{host_port}"

        # Wait for Bitbucket API to be ready
        ready = False
        for _ in range(45):
            try:
                req = urllib.request.Request(f"{base_url}/status")
                with urllib.request.urlopen(req, timeout=2) as resp:  # nosec B310
                    if resp.status == 200:
                        body = json.loads(resp.read().decode("utf-8"))
                        if body.get("state") == "RUNNING":
                            ready = True
                            break
            except (
                urllib.error.HTTPError,
                urllib.error.URLError,
                TimeoutError,
                OSError,
            ):
                time.sleep(1)

        if not ready:
            pytest.fail("Timed out waiting for Bitbucket Docker container to start.")

        admin_token = "bb-pat-admin-token-2026"
        discovery_token = "bb-pat-readonly-discovery-token-2026"
        auth_header = {
            "Authorization": f"Bearer {admin_token}",
            "Content-Type": "application/json",
        }

        # Seed Project MIG
        proj_req = urllib.request.Request(
            f"{base_url}/rest/api/1.0/projects",
            data=json.dumps({"key": "MIG", "name": "Migration Project"}).encode(
                "utf-8"
            ),
            headers=auth_header,
        )
        with urllib.request.urlopen(proj_req, timeout=5):  # nosec B310
            pass

        # Seed Repository core-repo
        repo_req = urllib.request.Request(
            f"{base_url}/rest/api/1.0/projects/MIG/repos",
            data=json.dumps({"name": "core-repo", "slug": "core-repo"}).encode("utf-8"),
            headers=auth_header,
        )
        with urllib.request.urlopen(repo_req, timeout=5):  # nosec B310
            pass

        # Seed Restrictions
        restrictions_payload = [
            {
                "type": "pull-request-only",
                "matcher": {
                    "id": "refs/heads/main",
                    "displayId": "main",
                    "type": {"id": "BRANCH"},
                },
                "users": [{"name": "alice"}],
                "groups": [{"name": "core-leads"}],
            },
            {
                "type": "fast-forward-only",
                "matcher": {
                    "id": "refs/heads/release/*",
                    "displayId": "release/*",
                    "type": {"id": "PATTERN"},
                },
                "users": [],
                "groups": [],
            },
            {
                "type": "no-deletes",
                "matcher": {
                    "id": "refs/heads/*",
                    "displayId": "*",
                    "type": {"id": "MODEL_BRANCH"},
                },
                "users": [],
                "groups": [],
            },
        ]
        rest_req = urllib.request.Request(
            f"{base_url}/rest/branch-permissions/2.0/projects/MIG/repos/core-repo/restrictions",
            data=json.dumps(restrictions_payload).encode("utf-8"),
            headers=auth_header,
        )
        with urllib.request.urlopen(rest_req, timeout=5):  # nosec B310
            pass

        # Seed PR Settings
        pr_settings_payload = {
            "requiredApprovers": 2,
            "requiredAllTasksComplete": True,
            "requiredAllApprovers": True,
            "unapproveOnNewChanges": True,
        }
        pr_req = urllib.request.Request(
            f"{base_url}/rest/api/1.0/projects/MIG/repos/core-repo/settings/pull-requests",
            data=json.dumps(pr_settings_payload).encode("utf-8"),
            headers=auth_header,
        )
        with urllib.request.urlopen(pr_req, timeout=5):  # nosec B310
            pass

        yield {
            "base_url": base_url,
            "project_key": "MIG",
            "repo_slug": "core-repo",
            "admin_token": admin_token,
            "discovery_token": discovery_token,
            "container_id": container_id,
        }
    finally:
        if container_id is not None:
            subprocess.run(  # nosec B603
                ["docker", "rm", "-f", container_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )


@pytest.fixture(scope="module")
def integration_spreadsheet_id() -> str:
    """Fixture providing the integration test spreadsheet ID from env or skipping."""
    import os

    spreadsheet_id = os.environ.get("INTEGRATION_SPREADSHEET_ID", "").strip()
    if not spreadsheet_id:
        pytest.skip(
            "INTEGRATION_SPREADSHEET_ID environment variable is not set; skipping live Google Sheets integration tests."
        )
    return spreadsheet_id


@pytest.fixture(scope="module")
def gcp_credentials_path() -> str:
    """Fixture providing path to valid GCP credentials JSON file or skipping."""
    import os

    for candidate in (
        "gcp-key.json",
        os.environ.get("GCP_KEY_PATH"),
        os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"),
        "gcp-api-keys.json",
    ):
        if candidate and os.path.exists(candidate):
            return candidate
    pytest.skip(
        "GCP credentials file (gcp-key.json) not found; skipping live Google Sheets integration tests."
    )


@pytest.fixture(scope="module")
def live_spreadsheet(gcp_credentials_path: str, integration_spreadsheet_id: str) -> Any:
    """Fixture providing a connected Spreadsheet client for live integration tests."""
    from gh_migration_inventory_manager.google import Credentials, Spreadsheet

    creds = Credentials(credentials_path=gcp_credentials_path)
    sheet = Spreadsheet(
        id=integration_spreadsheet_id,
        credentials=creds,
        sheet_name="Inventario",
    )
    return sheet


@pytest.fixture
def reset_topology_sheet(
    gcp_credentials_path: str, integration_spreadsheet_id: str
) -> Any:
    """Fixture ensuring the Topology tab exists and is reset for isolated test execution."""
    from gh_migration_inventory_manager.google import Credentials, Spreadsheet

    creds = Credentials(credentials_path=gcp_credentials_path)
    sheet = Spreadsheet(
        id=integration_spreadsheet_id,
        credentials=creds,
        sheet_name="Topology",
    )
    sheet.ensure_sheet()
    sheet.clear_tab()
    yield sheet
    sheet.clear_tab()


class _BitbucketCloudMockHandler(urllib.request.BaseHandler):
    pass


@pytest.fixture(scope="module")
def bitbucket_cloud_server() -> Generator[dict[str, Any], None, None]:
    """Pytest module-scoped fixture running a lightweight Bitbucket Cloud 2.0 REST simulator."""
    import http.server
    import threading

    request_counts: dict[str, int] = {
        "workspaces": 0,
        "repositories": 0,
        "branch_restrictions": 0,
        "permissions_groups": 0,
    }

    workspace_slug = "acme-corp"
    project_key = "PLAT"
    repo_slug = "core-api"
    auth_token = "wat-bitbucket-cloud-token-2026"

    class MockCloudHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass  # Suppress console logging

        def do_GET(self) -> None:  # noqa: N802
            auth = self.headers.get("Authorization", "")
            if not auth or f"Bearer {auth_token}" not in auth and "Basic " not in auth:
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    b'{"type": "error", "error": {"message": "Unauthorized"}}'
                )
                return

            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            # Route: /2.0/workspaces
            if path in ("/2.0/workspaces", "/workspaces"):
                request_counts["workspaces"] += 1
                payload = {
                    "pagelen": 10,
                    "values": [
                        {
                            "slug": workspace_slug,
                            "name": "Acme Corp",
                            "uuid": "{ws-uuid-1}",
                        }
                    ],
                }
                self._send_json(payload)
                return

            # Route: /2.0/repositories/{workspace}
            if path.startswith("/2.0/repositories/") or path.startswith(
                "/repositories/"
            ):
                parts = [
                    p
                    for p in path.split("/")
                    if p and p != "2.0" and p != "repositories"
                ]
                # /repositories/acme-corp
                if len(parts) == 1:
                    request_counts["repositories"] += 1
                    page = int(query.get("page", ["1"])[0])
                    if page == 1:
                        next_url = f"http://{self.headers['Host']}/2.0/repositories/{workspace_slug}?page=2"
                        payload = {
                            "pagelen": 1,
                            "next": next_url,
                            "values": [
                                {
                                    "slug": repo_slug,
                                    "name": "Core API",
                                    "project": {
                                        "key": project_key,
                                        "name": "Platform Engineering",
                                    },
                                    "links": {
                                        "clone": [
                                            {
                                                "name": "https",
                                                "href": f"https://bitbucket.org/{workspace_slug}/{repo_slug}.git",
                                            }
                                        ]
                                    },
                                    "mainbranch": {"name": "main"},
                                    "archived": False,
                                    "language": "java",
                                    "updated_on": "2026-11-01T12:00:00+00:00",
                                }
                            ],
                        }
                    else:
                        payload = {
                            "pagelen": 1,
                            "values": [
                                {
                                    "slug": "infra-deploy",
                                    "name": "Infra Deploy",
                                    "project": {
                                        "key": project_key,
                                        "name": "Platform Engineering",
                                    },
                                    "links": {
                                        "clone": [
                                            {
                                                "name": "https",
                                                "href": f"https://bitbucket.org/{workspace_slug}/infra-deploy.git",
                                            }
                                        ]
                                    },
                                    "mainbranch": {"name": "master"},
                                    "archived": False,
                                    "language": "terraform",
                                    "updated_on": "2026-11-01T12:00:00+00:00",
                                }
                            ],
                        }
                    self._send_json(payload)
                    return

                # /repositories/acme-corp/core-api
                if len(parts) == 2:
                    payload = {
                        "slug": parts[1],
                        "name": "Core API",
                        "mainbranch": {"name": "main"},
                    }
                    self._send_json(payload)
                    return

                # /repositories/acme-corp/core-api/commits
                if len(parts) == 3 and parts[2] == "commits":
                    payload = {
                        "values": [
                            {"hash": "11223344", "date": "2026-11-01T12:00:00+00:00"}
                        ]
                    }
                    self._send_json(payload)
                    return

                # /repositories/acme-corp/core-api/src
                if len(parts) == 3 and parts[2] == "src":
                    payload = {
                        "values": [
                            {"path": "pom.xml"},
                            {"path": "src/main/java/App.java"},
                        ]
                    }
                    self._send_json(payload)
                    return

                # /repositories/acme-corp/core-api/branch-restrictions
                if len(parts) == 3 and parts[2] == "branch-restrictions":
                    request_counts["branch_restrictions"] += 1
                    payload = {
                        "values": [
                            {
                                "kind": "require_approvals_to_merge",
                                "pattern": "main",
                                "value": 2,
                                "groups": [{"name": "Core Maintainers"}],
                            },
                            {
                                "kind": "require_passing_builds_to_merge",
                                "pattern": "main",
                                "value": 1,
                            },
                            {
                                "kind": "delete",
                                "pattern": "*",
                            },
                        ]
                    }
                    self._send_json(payload)
                    return

                # /repositories/acme-corp/core-api/permissions-config/groups
                if (
                    len(parts) == 4
                    and parts[2] == "permissions-config"
                    and parts[3] == "groups"
                ):
                    request_counts["permissions_groups"] += 1
                    payload = {
                        "values": [
                            {"group": {"name": "api-leads"}, "permission": "write"}
                        ]
                    }
                    self._send_json(payload)
                    return

            # Route: /2.0/workspaces/{workspace}/permissions-config/groups
            if "permissions-config/groups" in path and "workspaces" in path:
                request_counts["permissions_groups"] += 1
                payload = {
                    "values": [
                        {"group": {"name": "admins"}, "permission": "admin"},
                        {"group": {"name": "developers"}, "permission": "read"},
                    ]
                }
                self._send_json(payload)
                return

            self.send_response(404)
            self.end_headers()

        def _send_json(self, data: Any) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode("utf-8"))

    server = http.server.HTTPServer(("127.0.0.1", 0), MockCloudHandler)
    server_addr = server.server_address
    port = server_addr[1]
    base_url = f"http://127.0.0.1:{port}/2.0"

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        yield {
            "base_url": base_url,
            "workspace": workspace_slug,
            "project_key": project_key,
            "repo_slug": repo_slug,
            "token": auth_token,
            "request_counts": request_counts,
        }
    finally:
        server.shutdown()
        server.server_close()
