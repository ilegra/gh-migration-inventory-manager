"""Jenkins CI/CD pipeline scraper and REST Tree API transport client."""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import urllib.parse
import xml.etree.ElementTree as ET  # nosec B405
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

import urllib3
from urllib3.util import Retry

from gh_migration_inventory_manager.scrap import (
    Authenticator,
    BasicAuthenticator,
    Pipeline,
    PipelineScraper,
    PipelineTrigger,
    PipelineType,
    Repository,
    ScraperAuthenticationError,
    ScraperConnectionError,
    ScraperError,
    ScraperProvider,
    TokenAuthenticator,
    default_scraper_registry,
)

logger = logging.getLogger(__name__)


@runtime_checkable
class JenkinsTransport(Protocol):
    """Protocol defining network operations required to communicate with Jenkins."""

    base_url: str

    def get_json(self, path: str, tree: str | None = None) -> dict[str, Any]:
        """Fetch JSON payload from Jenkins API."""
        raise NotImplementedError

    def get_config_xml(self, path: str) -> str | None:
        """Fetch raw XML configuration from Jenkins job endpoint."""
        raise NotImplementedError


class JenkinsClient:
    """Transport client communicating with Jenkins REST API with built-in retries."""

    def __init__(
        self,
        base_url: str,
        auth: Authenticator | None = None,
        retries: int = 3,
        backoff_factor: float = 0.5,
        timeout: float = 30.0,
        pool_manager: urllib3.PoolManager | None = None,
    ) -> None:
        clean_url = (base_url or "").strip().rstrip("/")
        if not clean_url:
            raise ValueError("Jenkins URL cannot be empty.")
        parsed = urllib.parse.urlparse(clean_url)
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError(
                f"Unsupported URL scheme '{parsed.scheme}'. "
                "Jenkins URL must use http:// or https://"
            )

        self.base_url = clean_url
        self.auth = auth
        self.timeout = timeout
        self._crumb_cache: tuple[str, str] | None = None
        self._crumb_checked = False
        self._crumb_lock = threading.Lock()

        if pool_manager is not None:
            self._http = pool_manager
        else:
            retry_strategy = Retry(
                total=retries,
                backoff_factor=backoff_factor,
                status_forcelist=[429, 500, 502, 503, 504],
                allowed_methods=["GET"],
                raise_on_status=False,
                respect_retry_after_header=True,
            )
            self._http = urllib3.PoolManager(
                retries=retry_strategy,
                timeout=urllib3.Timeout(timeout),
                maxsize=16,
            )

    def _build_auth_headers(self) -> dict[str, str]:
        """Resolve authentication credentials and return appropriate HTTP headers."""
        if self.auth is None:
            return {}
        creds = self.auth.resolve_credentials()
        headers: dict[str, str] = {}
        if creds.token and not creds.username:
            headers["Authorization"] = f"Bearer {creds.token}"
        elif creds.username:
            secret = creds.password or creds.token or ""
            encoded = base64.b64encode(f"{creds.username}:{secret}".encode()).decode(
                "ascii"
            )
            headers["Authorization"] = f"Basic {encoded}"
        return headers

    def _get_crumb(self) -> tuple[str, str] | None:
        """Resolve Jenkins CSRF protection crumb if enabled."""
        if self._crumb_checked:
            return self._crumb_cache

        with self._crumb_lock:
            if self._crumb_checked:
                return self._crumb_cache

            crumb_url = f"{self.base_url}/crumbIssuer/api/json"
            headers = self._build_auth_headers()

            try:
                resp = self._http.request("GET", crumb_url, headers=headers)
                if resp.status == 200:
                    data = json.loads(resp.data.decode("utf-8"))
                    field = data.get("crumbRequestField")
                    crumb = data.get("crumb")
                    if field and crumb:
                        self._crumb_cache = (str(field), str(crumb))
                self._crumb_checked = True
                return self._crumb_cache
            except Exception:
                self._crumb_checked = True
                return None

    def get_json(self, path: str, tree: str | None = None) -> dict[str, Any]:
        """Fetch and decode JSON from the specified Jenkins API endpoint.

        Raises:
            ScraperAuthenticationError: If HTTP 401 or 403 occurs.
            ScraperConnectionError: If network disconnect or timeout occurs.
            ScraperError: For other HTTP errors or malformed payloads.
        """
        clean_path = path.strip("/")
        if clean_path:
            parts = [
                p.strip("/")
                for p in clean_path.split("/")
                if p.strip("/") and p != "job"
            ]
            clean_path = "/".join(
                f"job/{urllib.parse.quote(urllib.parse.unquote(p))}" for p in parts
            )
        endpoint = (
            f"{self.base_url}/{clean_path}/api/json"
            if clean_path
            else f"{self.base_url}/api/json"
        )

        params: dict[str, str] = {}
        if tree:
            params["tree"] = tree
        if params:
            endpoint = f"{endpoint}?{urllib.parse.urlencode(params)}"

        headers = self._build_auth_headers()
        crumb = self._get_crumb()
        if crumb:
            headers[crumb[0]] = crumb[1]

        try:
            resp = self._http.request("GET", endpoint, headers=headers)
        except (
            urllib3.exceptions.MaxRetryError,
            urllib3.exceptions.HTTPError,
            TimeoutError,
            OSError,
        ) as err:
            raise ScraperConnectionError(
                f"Failed to connect to Jenkins controller at '{endpoint}': {err}"
            ) from err

        if resp.status in (401, 403):
            raise ScraperAuthenticationError(
                f"Authentication failed for Jenkins controller at '{endpoint}' "
                f"(HTTP {resp.status})."
            )
        if resp.status == 404:
            raise ScraperError(
                f"Jenkins endpoint not found at '{endpoint}' (HTTP 404)."
            )
        if resp.status >= 400:
            raise ScraperError(
                f"Jenkins API returned HTTP {resp.status} for endpoint '{endpoint}'."
            )

        try:
            data = json.loads(resp.data.decode("utf-8"))
            if not isinstance(data, dict):
                return {}
            return data
        except Exception as err:
            raise ScraperError(
                f"Failed to parse JSON response from Jenkins at '{endpoint}': {err}"
            ) from err

    def get_config_xml(self, path: str) -> str | None:
        """Fetch raw XML configuration from Jenkins job endpoint.

        Args:
            path: Full job URL or job path relative to base_url.

        Returns:
            The raw XML configuration string if accessible, or None on error.
        """
        clean_path = path.strip("/")
        if clean_path.startswith(("http://", "https://")):
            endpoint = (
                clean_path
                if clean_path.endswith("/config.xml")
                else f"{clean_path.rstrip('/')}/config.xml"
            )
        else:
            if not clean_path.endswith("config.xml"):
                clean_path = f"{clean_path}/config.xml"
            endpoint = f"{self.base_url}/{clean_path}"

        headers = self._build_auth_headers()
        crumb = self._get_crumb()
        if crumb:
            headers[crumb[0]] = crumb[1]

        try:
            resp = self._http.request("GET", endpoint, headers=headers)
        except Exception:
            return None

        if resp.status == 200:
            try:
                data = resp.data
                if isinstance(data, bytes):
                    return data.decode("utf-8", errors="replace")
                return str(data)
            except Exception:
                return None
        return None


_TREE_QUERY = (
    "jobs[name,url,color,_class,disabled,assignedLabel[name],labelExpression,"
    "lastBuild[timestamp,result,number,builtOn,actions[libraries[name,defaultVersion,version]]],"
    "actions[causes[shortDescription,_class]],"
    "property[_class,branchConfigs[name],libraries[name,defaultVersion]],"
    "definition[_class,script,scriptPath,scm[_class,userRemoteConfigs[url],branches[name],locations[remote]]],"
    "factory[scriptPath],"
    "sources[source[_class,remote,remoteBase,repositoryUrl,serverUrl,repoOwner,repository,projectKey,repositorySlug,credentialsId]]]"
)

_LIBRARY_ANNOTATION_PATTERN = re.compile(
    r"@Library\s*\(\s*(?:\[([^\]]+)\]|['\"]([^'\"]+)['\"])\s*\)"
)
_QUOTED_STRING_PATTERN = re.compile(r"['\"]([^'\"]+)['\"]")
_AGENT_LABEL_PATTERN = re.compile(
    r"agent\s*\{[^}]*?label\s*['\"]([^'\"]+)['\"]", re.DOTALL | re.IGNORECASE
)
_NODE_CALL_PATTERN = re.compile(r"\bnode\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")

_INLINE_GIT_STEP_PATTERN = re.compile(
    r"""(?<!\.)\bgit(?:\s*\(\s*|\s+)(?:url:\s*)?['"]([^'"]+)['"]""",
    re.IGNORECASE,
)
_INLINE_USER_REMOTE_CONFIGS_PATTERN = re.compile(
    r"""userRemoteConfigs:\s*\[\s*\[.*?url:\s*['"]([^'"]+)['"]""",
    re.DOTALL | re.IGNORECASE,
)
_INLINE_LOCATIONS_PATTERN = re.compile(
    r"""locations:\s*\[\s*\[.*?remote:\s*['"]([^'"]+)['"]""",
    re.DOTALL | re.IGNORECASE,
)
_INLINE_BRANCH_PATTERN = re.compile(
    r"""\bbranch(?:es)?:\s*(?:\[\s*\[.*?name:\s*)?['"]([^'"]+)['"]""",
    re.DOTALL | re.IGNORECASE,
)

_SCP_URL_PATTERN = re.compile(r"^(?:[\w\.\-]+@)?([^:/]+):(.+)$")
_BITBUCKET_PROJ_URL_PATTERN = re.compile(
    r"(?:^|/)projects/([^/]+)/repos/([^/]+?)(?:\.git)?(?:/browse)?(?:/.*)?$",
    re.IGNORECASE,
)
_BITBUCKET_SCM_URL_PATTERN = re.compile(
    r"(?:^|/)scm/([^/]+)/([^/]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)
_SVN_PATH_STRIP_PATTERN = re.compile(
    r"/(?:trunk|branches(?:/[^/]+)?|tags(?:/[^/]+)?)(?:/.*)?$"
)
_SVN_BRANCH_TAG_PATTERN = re.compile(r"/(?:branches|tags)/([^/]+)")
_NON_SCP_SCHEMES = ("http://", "https://", "ssh://", "svn://", "file://")


def _clean_branch_spec(spec: str) -> str:
    """Strip git branch specification prefixes."""
    clean = spec.strip()
    return clean.removeprefix("*/").removeprefix("refs/heads/").strip()


def _extract_svn_branch(url: str) -> str:
    """Extract branch or tag name from Subversion URL, defaulting to trunk."""
    match = _SVN_BRANCH_TAG_PATTERN.search(url)
    return match.group(1) if match else "trunk"


def _is_bitbucket_cloud_host(host: str) -> bool:
    """Return True if host belongs to Bitbucket Cloud (bitbucket.org)."""
    clean_host = host.strip().lower()
    return clean_host == "bitbucket.org" or clean_host.endswith(".bitbucket.org")


def _is_bitbucket_cloud_url(url: str) -> bool:
    """Return True if the SCM or server URL points to Bitbucket Cloud."""
    clean_url = str(url or "").strip()
    if not clean_url:
        return False
    host = ""
    if not clean_url.startswith(_NON_SCP_SCHEMES):
        scp_match = _SCP_URL_PATTERN.match(clean_url)
        if scp_match:
            host = scp_match.group(1)
        else:
            try:
                host = urllib.parse.urlsplit(clean_url).hostname or ""
            except ValueError:
                return False
    else:
        try:
            host = urllib.parse.urlsplit(clean_url).hostname or ""
        except ValueError:
            return False
    return _is_bitbucket_cloud_host(host)


_SOURCE_XML_FIELDS = (
    "serverUrl",
    "repoOwner",
    "repository",
    "repositoryUrl",
    "remote",
    "remoteBase",
    "projectKey",
    "repositorySlug",
    "credentialsId",
)


def _parse_config_xml(xml_text: str) -> dict[str, Any] | None:
    """Parse Jenkins job config.xml for definition, SCM, and multibranch metadata."""
    try:
        root = ET.fromstring(xml_text)  # nosec B314
    except Exception:
        return None

    def_elem = root.find("definition")
    scm_elem = def_elem.find("scm") if def_elem is not None else root.find("scm")

    def_class = def_elem.get("class", "") if def_elem is not None else ""
    script_path: str | None = None
    script: str | None = None

    if def_elem is not None:
        sp_elem = def_elem.find("scriptPath")
        if sp_elem is not None and sp_elem.text:
            script_path = sp_elem.text.strip()
        sc_elem = def_elem.find("script")
        if sc_elem is not None and sc_elem.text:
            script = sc_elem.text

    scm_data: dict[str, Any] = {}
    if scm_elem is not None:
        scm_class = scm_elem.get("class", "")
        urls: list[dict[str, str]] = []
        for u in scm_elem.findall(".//userRemoteConfigs//url"):
            if u.text and u.text.strip():
                urls.append({"url": u.text.strip()})
        if not urls:
            for u in scm_elem.findall(".//url"):
                if u.text and u.text.strip():
                    urls.append({"url": u.text.strip()})

        branches: list[dict[str, str]] = []
        for b in scm_elem.findall(".//branches//name"):
            if b.text and b.text.strip():
                branches.append({"name": b.text.strip()})
        if not branches:
            for b in scm_elem.findall(".//name"):
                if b.text and b.text.strip():
                    branches.append({"name": b.text.strip()})

        locations: list[dict[str, str]] = []
        for loc in scm_elem.findall(".//locations//remote"):
            if loc.text and loc.text.strip():
                locations.append({"remote": loc.text.strip()})
        if not locations:
            for loc in scm_elem.findall(".//remote"):
                if loc.text and loc.text.strip():
                    locations.append({"remote": loc.text.strip()})

        scm_data = {
            "_class": scm_class,
            "userRemoteConfigs": urls,
            "branches": branches,
            "locations": locations,
        }

    parsed_sources: list[dict[str, Any]] = []
    sources_elem = root.find("sources")
    if sources_elem is not None:
        for src_elem in sources_elem.findall(".//source"):
            src_dict: dict[str, str] = {}
            src_class = (src_elem.get("class") or "").strip()
            if src_class:
                src_dict["_class"] = src_class
            for field in _SOURCE_XML_FIELDS:
                child = src_elem.find(field)
                if child is not None and child.text and child.text.strip():
                    src_dict[field] = child.text.strip()
            if src_dict:
                parsed_sources.append({"source": src_dict})

    factory_script_path: str | None = None
    factory_elem = root.find("factory")
    if factory_elem is not None:
        factory_sp = factory_elem.find("scriptPath")
        if factory_sp is not None and factory_sp.text and factory_sp.text.strip():
            factory_script_path = factory_sp.text.strip()

    return {
        "definition": {
            "_class": def_class,
            "scriptPath": script_path,
            "script": script,
            "scm": scm_data,
        },
        "sources": parsed_sources,
        "factory_script_path": factory_script_path,
    }


class JenkinsPipelineScraper(PipelineScraper):
    """Platform discovery scraper for Jenkins CI/CD controllers."""

    scraper_type: str = "pipeline"
    target_type: str = "pipeline"

    def __init__(
        self,
        client: JenkinsClient | JenkinsTransport,
        tree_depth: int = 5,
        staleness_days: int = 180,
        page_size: int = 250,
        max_workers: int = 8,
    ) -> None:
        if tree_depth < 1:
            raise ValueError("Tree depth must be at least 1.")
        if staleness_days < 0:
            raise ValueError("Staleness days cannot be negative.")
        if page_size < 1:
            raise ValueError("Page size must be at least 1.")
        if max_workers < 1:
            raise ValueError("Max workers must be at least 1.")

        self.client = client
        self.tree_depth = tree_depth
        self.staleness_days = staleness_days
        self.page_size = page_size
        self.max_workers = max_workers

    def _resolve_pipeline_type(
        self, job_class: str, definition: dict[str, Any]
    ) -> PipelineType:
        """Classify pipeline type based on Jenkins job class and definition."""
        cls_lower = (job_class or "").lower()
        if "workflowmultibranch" in cls_lower:
            return PipelineType.MULTIBRANCH
        if "workflowjob" in cls_lower:
            def_cls = str(definition.get("_class", "")).lower()
            if "cpsscmflowdefinition" in def_cls:
                return PipelineType.DECLARATIVE
            if "cpsflowdefinition" in def_cls:
                return PipelineType.SCRIPTED
            return PipelineType.DECLARATIVE
        if "freestyleproject" in cls_lower:
            return PipelineType.FREESTYLE
        if "matrixproject" in cls_lower:
            return PipelineType.MATRIX
        return PipelineType.UNKNOWN

    @staticmethod
    def parse_scm_url(url: str) -> tuple[str | None, str]:
        """Extract canonical project and repository slug from remote SCM URL.

        Handles:
        - Bitbucket Server HTTP: /scm/<project>/<repo>.git
        - Bitbucket Server Web: /projects/<project>/repos/<repo>(/browse)?
        - Bitbucket Server SSH: ssh://git@<host>[:port]/<project>/<repo>.git
        - SCP-style SSH: git@<host>:<project>/<repo>.git
        - Bitbucket Cloud / GitHub: https://<host>/<org>/<repo>.git
        - GitLab: https://gitlab.com/<group>/<subgroup>/<repo>.git
        - Subversion (SVN): <base>/<project>/<repo>/trunk
                            <base>/<repo>/trunk
        - Generic Fallback: >= 2 segments -> (second-to-last, last)
                            1 segment -> (None, last)
        """
        clean_url = str(url or "").strip()
        if not clean_url:
            return None, ""

        if not clean_url.startswith(_NON_SCP_SCHEMES):
            scp_match = _SCP_URL_PATTERN.match(clean_url)
            if scp_match:
                host = scp_match.group(1).lower()
                path = scp_match.group(2).strip("/")
            else:
                try:
                    parsed = urllib.parse.urlsplit(clean_url)
                    path = parsed.path.strip("/")
                    host = (parsed.hostname or "").lower()
                except ValueError as exc:
                    logger.debug(
                        "Failed to parse SCM URL '%s' via urlsplit: %s",
                        clean_url,
                        exc,
                    )
                    raw = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://[^/]*", "", clean_url)
                    path = raw.split("?")[0].split("#")[0].strip("/")
                    host = ""
        else:
            try:
                parsed = urllib.parse.urlsplit(clean_url)
                path = parsed.path.strip("/")
                host = (parsed.hostname or "").lower()
            except ValueError as exc:
                logger.debug(
                    "Failed to parse SCM URL '%s' via urlsplit: %s",
                    clean_url,
                    exc,
                )
                raw = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://[^/]*", "", clean_url)
                path = raw.split("?")[0].split("#")[0].strip("/")
                host = ""

        path_lower = path.lower()
        if "projects/" in path_lower:
            bb_proj_match = _BITBUCKET_PROJ_URL_PATTERN.search(path)
            if bb_proj_match:
                return (
                    bb_proj_match.group(1),
                    bb_proj_match.group(2).removesuffix(".git"),
                )

        if "scm/" in path_lower:
            bb_scm_match = _BITBUCKET_SCM_URL_PATTERN.search(path)
            if bb_scm_match:
                return (
                    bb_scm_match.group(1),
                    bb_scm_match.group(2).removesuffix(".git"),
                )

        svn_detected = (
            clean_url.startswith("svn://")
            or "/trunk" in path
            or "/branches/" in path
            or "/tags/" in path
        )
        if svn_detected:
            path = _SVN_PATH_STRIP_PATTERN.sub("", "/" + path).strip("/")
            for prefix in ("svn/", "repos/"):
                if path.startswith(prefix) and len(path) > len(prefix):
                    path = path.removeprefix(prefix)
                    break

        segments = [s for s in path.split("/") if s]
        if not segments:
            return None, ""

        repo_slug = segments[-1].removesuffix(".git")
        if len(segments) == 1:
            return None, repo_slug

        if "gitlab" in host:
            project_slug = "/".join(segments[:-1])
            return project_slug, repo_slug

        if _is_bitbucket_cloud_host(host):
            return None, repo_slug

        project_slug = segments[-2]
        return project_slug, repo_slug

    _parse_scm_url = parse_scm_url

    def _extract_repository(
        self, definition: dict[str, Any], sources: list[dict[str, Any]]
    ) -> tuple[Repository | None, str | None, str | None]:
        """Extract SCM repository linkage, file path, and target branch."""
        scm = definition.get("scm") or {}
        file_path = definition.get("scriptPath")

        remote_configs = scm.get("userRemoteConfigs") or []
        for rc in remote_configs:
            url = rc.get("url")
            if url:
                clean_url = str(url).strip()
                branches = scm.get("branches") or []
                branch = None
                if branches and isinstance(branches, list):
                    branch_spec = branches[0].get("name", "")
                    branch = _clean_branch_spec(branch_spec) or None

                project, repo_name = self.parse_scm_url(clean_url)
                repo = Repository(
                    name=repo_name,
                    project=project,
                    url=clean_url,
                    default_branch=branch,
                )
                return repo, file_path, branch

        locations = scm.get("locations") or []
        for loc in locations:
            remote = loc.get("remote")
            if remote:
                clean_remote = str(remote).strip()
                project, repo_name = self.parse_scm_url(clean_remote)
                branch = _extract_svn_branch(clean_remote)

                repo = Repository(
                    name=repo_name,
                    project=project,
                    url=clean_remote,
                    default_branch=branch,
                )
                return repo, file_path, branch

        for src_entry in sources:
            source = src_entry.get("source") or {}
            remote = (
                source.get("remote")
                or source.get("repositoryUrl")
                or source.get("remoteBase")
            )
            clean_remote = str(remote).strip() if remote else ""
            server_url = str(source.get("serverUrl") or "").strip().rstrip("/")
            is_bb_cloud = _is_bitbucket_cloud_url(
                clean_remote
            ) or _is_bitbucket_cloud_url(server_url)

            raw_project_key = source.get("projectKey")
            raw_proj = raw_project_key or source.get("repoOwner")
            raw_owner = str(raw_proj).strip() if raw_proj else None
            project = None if (is_bb_cloud and not raw_project_key) else raw_owner
            raw_repo = source.get("repositorySlug") or source.get("repository")
            repo_name = str(raw_repo or "").strip()

            if clean_remote and (not project or not repo_name):
                parsed_proj, parsed_repo = self.parse_scm_url(clean_remote)
                if not project and not is_bb_cloud:
                    project = parsed_proj
                if not repo_name:
                    repo_name = parsed_repo

            if not clean_remote and raw_owner and repo_name and server_url:
                clean_remote = f"{server_url}/{raw_owner}/{repo_name}"

            if repo_name:
                repo = Repository(
                    name=repo_name,
                    project=project,
                    url=clean_remote,
                    default_branch=None,
                )
                return repo, file_path, None

        script = str(definition.get("script") or "")
        if script:
            matched_url: str | None = None
            script_branch: str | None = None

            remote_configs_match = _INLINE_USER_REMOTE_CONFIGS_PATTERN.search(script)
            if remote_configs_match:
                matched_url = remote_configs_match.group(1).strip()
            else:
                locations_match = _INLINE_LOCATIONS_PATTERN.search(script)
                if locations_match:
                    matched_url = locations_match.group(1).strip()
                    script_branch = _extract_svn_branch(matched_url)
                else:
                    git_step_match = _INLINE_GIT_STEP_PATTERN.search(script)
                    if git_step_match:
                        matched_url = git_step_match.group(1).strip()

            if matched_url:
                branch_match = _INLINE_BRANCH_PATTERN.search(script)
                if branch_match:
                    clean_branch = _clean_branch_spec(branch_match.group(1))
                    if clean_branch:
                        script_branch = clean_branch
                elif not script_branch and (
                    "branches/" in matched_url or "tags/" in matched_url
                ):
                    script_branch = _extract_svn_branch(matched_url)

                project, repo_name = self.parse_scm_url(matched_url)
                repo = Repository(
                    name=repo_name,
                    project=project,
                    url=matched_url,
                    default_branch=script_branch,
                )
                return repo, file_path, script_branch

        return None, file_path, None

    def _extract_triggers(self, job_data: dict[str, Any]) -> list[PipelineTrigger]:
        """Detect execution triggers from job causes or properties."""
        triggers: list[PipelineTrigger] = []
        actions = job_data.get("actions") or []
        for act in actions:
            if not isinstance(act, dict):
                continue
            causes = act.get("causes") or []
            for c in causes:
                desc = str(c.get("shortDescription", "")).lower()
                cls_name = str(c.get("_class", "")).lower()
                if "timer" in desc or "timer" in cls_name:
                    if PipelineTrigger.SCHEDULE not in triggers:
                        triggers.append(PipelineTrigger.SCHEDULE)
                elif "push" in desc or "github" in desc or "webhook" in desc:
                    if PipelineTrigger.WEBHOOK not in triggers:
                        triggers.append(PipelineTrigger.WEBHOOK)
                elif "user" in desc or "user" in cls_name:
                    if PipelineTrigger.MANUAL not in triggers:
                        triggers.append(PipelineTrigger.MANUAL)
                elif (
                    "upstream" in desc
                    or "started by project" in desc
                    or "upstream" in cls_name
                ):
                    if PipelineTrigger.UPSTREAM not in triggers:
                        triggers.append(PipelineTrigger.UPSTREAM)
                elif "scm" in desc or "polling" in desc or "scm" in cls_name:
                    if PipelineTrigger.SCM_POLLING not in triggers:
                        triggers.append(PipelineTrigger.SCM_POLLING)
        return triggers

    def _extract_shared_libraries(self, job_data: dict[str, Any]) -> list[str]:
        """Extract referenced shared libraries from actions, properties, or scripts."""
        libs: set[str] = set()

        last_build = job_data.get("lastBuild") or {}
        actions = last_build.get("actions") or []
        properties = job_data.get("property") or []
        if isinstance(properties, dict):
            properties = [properties]

        for container in (*actions, *properties):
            if isinstance(container, dict):
                for lib in container.get("libraries") or []:
                    if isinstance(lib, dict) and lib.get("name"):
                        name = str(lib["name"]).strip()
                        if name:
                            libs.add(name)

        definition = job_data.get("definition") or {}
        script = definition.get("script")
        if script and isinstance(script, str):
            for match in _LIBRARY_ANNOTATION_PATTERN.finditer(script):
                if match.group(1):
                    for item in _QUOTED_STRING_PATTERN.findall(match.group(1)):
                        clean_lib = item.strip().split("@")[0]
                        if clean_lib:
                            libs.add(clean_lib)
                elif match.group(2):
                    clean_lib = match.group(2).strip().split("@")[0]
                    if clean_lib:
                        libs.add(clean_lib)

        return sorted(libs)

    def _extract_agent_labels(self, job_data: dict[str, Any]) -> list[str]:
        """Extract runner/agent labels from assigned labels, expressions, or scripts."""
        labels: set[str] = set()

        assigned_label = job_data.get("assignedLabel")
        if isinstance(assigned_label, dict):
            name = assigned_label.get("name")
            if name and isinstance(name, str) and name.strip():
                labels.add(name.strip())

        label_expr = job_data.get("labelExpression")
        if label_expr and isinstance(label_expr, str) and label_expr.strip():
            labels.add(label_expr.strip())

        definition = job_data.get("definition") or {}
        script = definition.get("script")
        if script and isinstance(script, str):
            for match in _AGENT_LABEL_PATTERN.finditer(script):
                val = match.group(1).strip()
                if val:
                    labels.add(val)
            for match in _NODE_CALL_PATTERN.finditer(script):
                val = match.group(1).strip()
                if val:
                    labels.add(val)

        last_build = job_data.get("lastBuild") or {}
        built_on = last_build.get("builtOn")
        if built_on and isinstance(built_on, str):
            clean_built = built_on.strip()
            if clean_built and clean_built.lower() not in ("master", "built-in"):
                labels.add(clean_built)

        return sorted(labels)

    def _fetch_job_config_xml(
        self, job_data: dict[str, Any], full_path: str
    ) -> str | None:
        """Attempt to fetch config.xml for a Jenkins job using transport client."""
        if not hasattr(self.client, "get_config_xml"):
            return None
        url = str(job_data.get("url", "")).strip()
        target = url if url else full_path
        if not target:
            return None
        try:
            xml_data = self.client.get_config_xml(target)
            if isinstance(xml_data, str) and xml_data.strip():
                return xml_data
        except Exception:
            return None
        return None

    def _fetch_configs_for_jobs(
        self, leaf_jobs: list[tuple[dict[str, Any], str]]
    ) -> list[str | None]:
        """Fetch config.xml for a batch of leaf jobs using bounded concurrency."""
        if not leaf_jobs:
            return []
        if self.max_workers == 1 or len(leaf_jobs) == 1:
            return [
                self._fetch_job_config_xml(job, full_path)
                for job, full_path in leaf_jobs
            ]

        worker_count = min(self.max_workers, len(leaf_jobs))
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = [
                executor.submit(self._fetch_job_config_xml, job, full_path)
                for job, full_path in leaf_jobs
            ]
            return [future.result() for future in futures]

    def _traverse_folder(self, folder_path: str, current_depth: int) -> list[Pipeline]:
        """Recursively query Jenkins folders and discover pipeline entities."""
        if current_depth > self.tree_depth:
            return []

        raw_jobs: list[dict[str, Any]] = []
        start = 0
        while True:
            end = start + self.page_size
            paginated_tree = f"{_TREE_QUERY}{{{start},{end}}}"
            try:
                payload = self.client.get_json(folder_path, tree=paginated_tree)
            except ScraperError as err:
                if start > 0 and ("500" in str(err) or "IndexOutOfBounds" in str(err)):
                    break
                if current_depth > 1:
                    logger.warning(
                        "Skipping folder '%s' due to error: %s", folder_path, err
                    )
                    return []
                raise

            batch = payload.get("jobs", [])
            if not isinstance(batch, list) or not batch:
                break
            raw_jobs.extend(batch)
            if len(batch) < self.page_size:
                break
            start = end

        pipelines: list[Pipeline] = []
        leaf_jobs: list[tuple[dict[str, Any], str]] = []

        now = datetime.now(UTC)

        for job in raw_jobs:
            if not isinstance(job, dict):
                continue

            name = str(job.get("name") or "")
            job_class = str(job.get("_class", ""))
            full_path = f"{folder_path}/{name}" if folder_path else name

            is_folder = (
                "folder" in job_class.lower()
                or "organizationfolder" in job_class.lower()
            )
            if is_folder:
                sub_pipelines = self._traverse_folder(full_path, current_depth + 1)
                pipelines.extend(sub_pipelines)
                continue

            leaf_jobs.append((job, full_path))

        config_xmls = self._fetch_configs_for_jobs(leaf_jobs)

        for (job, full_path), config_xml in zip(leaf_jobs, config_xmls, strict=True):
            name = str(job.get("name") or "")
            job_class = str(job.get("_class", ""))
            url = str(job.get("url", "")).strip()

            tree_definition = job.get("definition")
            tree_sources = job.get("sources") or []
            tree_factory = job.get("factory")
            tree_factory_script_path = (
                str(tree_factory.get("scriptPath") or "").strip() or None
                if isinstance(tree_factory, dict)
                else None
            )

            definition: dict[str, Any] = (
                dict(tree_definition) if isinstance(tree_definition, dict) else {}
            )
            sources: list[dict[str, Any]] = list(tree_sources)
            factory_script_path = tree_factory_script_path

            if config_xml:
                parsed = _parse_config_xml(config_xml)
                if parsed is not None:
                    parsed_def = parsed["definition"]
                    if (
                        parsed_def.get("_class")
                        or parsed_def.get("scm")
                        or parsed_def.get("script")
                        or parsed_def.get("scriptPath")
                    ):
                        definition = parsed_def
                    if parsed["sources"]:
                        sources = parsed["sources"]
                    if parsed["factory_script_path"]:
                        factory_script_path = parsed["factory_script_path"]

            if factory_script_path and not definition.get("scriptPath"):
                definition = {**definition, "scriptPath": factory_script_path}

            if definition:
                job["definition"] = definition

            pipeline_type = self._resolve_pipeline_type(job_class, definition)

            repository, file_path, branch = self._extract_repository(
                definition, sources
            )
            triggers = self._extract_triggers(job)
            shared_components = self._extract_shared_libraries(job)
            execution_environment = self._extract_agent_labels(job)

            last_build = job.get("lastBuild") or {}
            ts_millis = last_build.get("timestamp")
            last_build_dt: datetime | None = None
            if ts_millis and isinstance(ts_millis, int | float):
                last_build_dt = datetime.fromtimestamp(ts_millis / 1000.0, tz=UTC)

            last_status = last_build.get("result")
            disabled = bool(job.get("disabled", False))

            is_stale = False
            if self.staleness_days > 0 and last_build_dt:
                age_days = (now - last_build_dt).days
                if age_days > self.staleness_days:
                    is_stale = True
                    disabled = True

            project = (
                str(getattr(repository, "project", "") or "").strip()
                if repository is not None
                else ""
            )
            if not project and repository is None and "/" in full_path:
                project = full_path.split("/", 1)[0].strip()

            pipe = Pipeline(
                name=name,
                platform="jenkins",
                full_path=full_path,
                url=url,
                pipeline_type=pipeline_type,
                repository=repository,
                project=project,
                file_path=file_path,
                branch=branch,
                triggers=triggers,
                shared_components=shared_components,
                execution_environment=execution_environment,
                last_build_timestamp=last_build_dt,
                last_status=str(last_status) if last_status else None,
                disabled=disabled,
                metadata={
                    "_class": job_class,
                    "color": job.get("color"),
                    "is_stale": is_stale,
                },
            )
            pipelines.append(pipe)

        return pipelines

    def scrape(self) -> list[Pipeline]:
        """Discover and return all CI/CD pipelines from the Jenkins controller."""
        return self._traverse_folder(folder_path="", current_depth=1)


class JenkinsScraperProvider(ScraperProvider):
    """Provider exposing Jenkins discovery and scraping configuration to the CLI."""

    default_sheet_name: str = "Workflows"
    target_type: str = "pipeline"

    @property
    def platform_name(self) -> str:
        return "jenkins"

    @property
    def description(self) -> str:
        return "Jenkins CI/CD controller workflow and pipeline scraper"

    def configure_parser(self, parser: Any) -> None:
        """Add Jenkins-specific CLI arguments to the subparser."""
        parser.add_argument(
            "--url",
            required=True,
            help="Jenkins controller base URL (http:// or https://)",
        )
        parser.add_argument(
            "--username",
            default=None,
            help="Jenkins authentication username",
        )
        parser.add_argument(
            "--password",
            default=None,
            help="Jenkins authentication password",
        )
        parser.add_argument(
            "--token",
            default=None,
            help="Jenkins API token or bearer token",
        )
        parser.add_argument(
            "--tree-depth",
            type=int,
            default=5,
            help="Maximum recursion depth for folder hierarchies (default: 5)",
        )
        parser.add_argument(
            "--staleness-days",
            type=int,
            default=180,
            help="Age threshold in days to flag inactive jobs (default: 180)",
        )
        parser.add_argument(
            "--page-size",
            type=int,
            default=250,
            help="Maximum jobs fetched per page in folder queries (default: 250)",
        )
        parser.add_argument(
            "--max-workers",
            type=int,
            default=8,
            help="Maximum concurrent workers for fetching job config.xml (default: 8)",
        )

    def create_scraper(self, args: Any) -> JenkinsPipelineScraper:
        """Build JenkinsPipelineScraper from parsed CLI arguments."""
        auth: Authenticator | None = None
        username = getattr(args, "username", None)
        password = getattr(args, "password", None)
        token = getattr(args, "token", None)

        if username and (password is not None or token is not None):
            secret = password if password is not None else (token or "")
            auth = BasicAuthenticator(username=username, password=secret)
        elif token:
            auth = TokenAuthenticator(token=token)

        client = JenkinsClient(
            base_url=getattr(args, "url", "") or "",
            auth=auth,
        )

        tree_depth = getattr(args, "tree_depth", 5) or 5
        staleness_days = getattr(args, "staleness_days", 180) or 180
        page_size = getattr(args, "page_size", 250) or 250
        max_workers = getattr(args, "max_workers", 8) or 8

        return JenkinsPipelineScraper(
            client=client,
            tree_depth=int(tree_depth),
            staleness_days=int(staleness_days),
            page_size=int(page_size),
            max_workers=int(max_workers),
        )


default_scraper_registry.register(JenkinsScraperProvider())


__all__ = [
    "JenkinsClient",
    "JenkinsPipelineScraper",
    "JenkinsScraperProvider",
    "JenkinsTransport",
]
