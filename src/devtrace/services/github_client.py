
"""Small, read-only client for the GitHub REST API."""

from __future__ import annotations

from io import BytesIO
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urljoin, urlparse
from zipfile import BadZipFile, ZipFile, ZipInfo

import httpx

from devtrace.config import GitHubSettings
from devtrace.models.analysis import MAX_LOG_CHARACTERS
from devtrace.models.github import GitHubRepository, WorkflowRun


class GitHubClientError(Exception):
    """Base exception carrying a safe public HTTP response description."""

    status_code = 502
    public_detail = "GitHub integration is temporarily unavailable."


class GitHubAuthenticationError(GitHubClientError):
    status_code = 401
    public_detail = "GitHub authentication failed. Check the configured token."


class GitHubPermissionError(GitHubClientError):
    status_code = 403
    public_detail = "The configured token does not have permission for this GitHub resource."


class GitHubRateLimitError(GitHubClientError):
    status_code = 429
    public_detail = "GitHub API rate limit exceeded. Retry after the rate limit resets."


class GitHubNotFoundError(GitHubClientError):
    status_code = 404
    public_detail = "The requested GitHub resource was not found or is unavailable to this token."


class GitHubLogsUnavailableError(GitHubClientError):
    status_code = 404
    public_detail = "Workflow logs are unavailable or have expired."


class GitHubLogSizeError(GitHubClientError):
    status_code = 413
    public_detail = "Workflow logs exceed the current safe analysis size limit."


class GitHubResponseError(GitHubClientError):
    """A non-specific upstream failure that excludes response content."""


class GitHubClient:
    """Read-only GitHub REST API client with token-safe error handling."""

    _archive_limit_bytes = 10 * 1024 * 1024
    _max_archive_redirects = 3
    _max_log_files = 100
    _max_log_file_bytes = 512 * 1024
    _max_log_filename_characters = 512

    def __init__(
        self,
        settings: GitHubSettings,
        client: httpx.Client | None = None,
    ) -> None:
        self._client = client or httpx.Client(
            base_url=settings.api_base_url,
            timeout=httpx.Timeout(20.0),
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {settings.token}",
                "X-GitHub-Api-Version": "2026-03-10",
                "User-Agent": "devtrace/0.2",
            },
        )
        self._owns_client = client is None

    def close(self) -> None:
        """Close the owned HTTP connection pool."""
        if self._owns_client:
            self._client.close()

    def list_repositories(
        self,
        *,
        page: int,
        per_page: int,
    ) -> list[GitHubRepository]:
        """List repositories accessible to the authenticated user."""
        payload = self._request_json(
            "GET",
            "/user/repos",
            params={
                "affiliation": "owner,collaborator,organization_member",
                "sort": "updated",
                "direction": "desc",
                "page": page,
                "per_page": per_page,
            },
        )

        if not isinstance(payload, list):
            raise GitHubResponseError()

        return [
            self._repository_from_payload(item)
            for item in payload
        ]

    def list_workflow_runs(
        self,
        owner: str,
        repo: str,
        *,
        status: str | None,
        page: int,
        per_page: int,
    ) -> tuple[int, list[WorkflowRun]]:
        """List workflow runs for a repository."""
        params: dict[str, Any] = {
            "page": page,
            "per_page": per_page,
        }

        if status:
            params["status"] = status

        payload = self._request_json(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs",
            params=params,
        )

        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("workflow_runs"), list)
        ):
            raise GitHubResponseError()

        total_count = payload.get("total_count", 0)

        if (
            isinstance(total_count, bool)
            or not isinstance(total_count, int)
            or total_count < 0
        ):
            raise GitHubResponseError()

        return (
            total_count,
            [
                self._workflow_run_from_payload(item)
                for item in payload["workflow_runs"]
            ],
        )

    def get_workflow_run(
        self,
        owner: str,
        repo: str,
        run_id: int,
    ) -> WorkflowRun:
        """Retrieve metadata for one workflow run."""
        payload = self._request_json(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs/{run_id}",
        )

        if not isinstance(payload, dict):
            raise GitHubResponseError()

        return self._workflow_run_from_payload(payload)

    def download_workflow_run_logs(
        self,
        owner: str,
        repo: str,
        run_id: int,
    ) -> tuple[str, list[str]]:
        """Download a bounded workflow log archive."""
        response = self._request(
            "GET",
            f"/repos/{owner}/{repo}/actions/runs/{run_id}/logs",
            follow_redirects=False,
        )

        if response.status_code in {404, 410}:
            raise GitHubLogsUnavailableError()

        self._raise_for_status(response)

        if response.status_code != 302:
            raise GitHubLogsUnavailableError()

        location = response.headers.get("Location")

        if not location:
            raise GitHubLogsUnavailableError()

        archive_url = urljoin(
            str(response.request.url),
            location,
        )

        archive = self._download_archive(archive_url)

        return self._extract_logs(archive)

    def _download_archive(self, initial_url: str) -> bytes:
        """Follow validated HTTPS redirects and stream a bounded archive."""
        current_url = initial_url

        for redirect_number in range(
            self._max_archive_redirects + 1
        ):
            if not self._is_safe_archive_url(current_url):
                raise GitHubLogsUnavailableError()

            request = self._client.build_request(
                "GET",
                current_url,
                headers={"Accept": "application/zip"},
            )

            # Never send GitHub API credentials to archive storage.
            request.headers.pop("Authorization", None)

            response: httpx.Response | None = None

            try:
                response = self._client.send(
                    request,
                    stream=True,
                    follow_redirects=False,
                )

                if response.status_code in {404, 410}:
                    raise GitHubLogsUnavailableError()

                if response.status_code in {
                    301,
                    302,
                    303,
                    307,
                    308,
                }:
                    if redirect_number >= self._max_archive_redirects:
                        raise GitHubLogsUnavailableError()

                    location = response.headers.get("Location")

                    if not location:
                        raise GitHubLogsUnavailableError()

                    next_url = urljoin(
                        str(response.request.url),
                        location,
                    )

                    if not self._is_safe_archive_url(next_url):
                        raise GitHubLogsUnavailableError()

                    current_url = next_url
                    continue

                self._raise_for_status(response)

                content_length = response.headers.get("Content-Length")

                if content_length is not None:
                    try:
                        declared_size = int(content_length)
                    except ValueError as exc:
                        raise GitHubResponseError() from exc

                    if declared_size < 0:
                        raise GitHubResponseError()

                    if declared_size > self._archive_limit_bytes:
                        raise GitHubLogSizeError()

                chunks: list[bytes] = []
                total_bytes = 0

                for chunk in response.iter_bytes(
                    chunk_size=64 * 1024
                ):
                    total_bytes += len(chunk)

                    if total_bytes > self._archive_limit_bytes:
                        raise GitHubLogSizeError()

                    chunks.append(chunk)

                if total_bytes == 0:
                    raise GitHubLogsUnavailableError()

                return b"".join(chunks)

            except httpx.RequestError as exc:
                raise GitHubResponseError() from exc

            finally:
                if response is not None:
                    response.close()

        raise GitHubLogsUnavailableError()

    @staticmethod
    def _is_safe_archive_url(value: str) -> bool:
        """Allow only HTTPS URLs from approved GitHub archive hosts."""
        try:
            parts = urlparse(value)
            hostname = (parts.hostname or "").lower()

            if parts.scheme.lower() != "https":
                return False

            if not hostname:
                return False

            if parts.username is not None or parts.password is not None:
                return False

            if parts.port not in (None, 443):
                return False

            allowed_hosts = {
                "github.com",
                "api.github.com",
                "objects.githubusercontent.com",
                "github-releases.githubusercontent.com",
                "github-cloud.s3.amazonaws.com",
            }

            if hostname not in allowed_hosts:
                return False

            if any(ord(character) < 32 for character in value):
                return False

            return True

        except (ValueError, TypeError):
            return False

    def _request_json(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> Any:
        response = self._request(method, path, **kwargs)
        self._raise_for_status(response)

        try:
            return response.json()
        except ValueError as exc:
            raise GitHubResponseError() from exc

    def _request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> httpx.Response:
        try:
            return self._client.request(
                method,
                path,
                **kwargs,
            )
        except httpx.RequestError as exc:
            raise GitHubResponseError() from exc

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        """Map upstream failures to safe application exceptions."""
        if response.status_code < 400:
            return

        if response.status_code == 401:
            raise GitHubAuthenticationError()

        if response.status_code == 403:
            if response.headers.get("X-RateLimit-Remaining") == "0":
                raise GitHubRateLimitError()

            raise GitHubPermissionError()

        if response.status_code == 404:
            raise GitHubNotFoundError()

        raise GitHubResponseError()

    @staticmethod
    def _repository_from_payload(
        payload: Any,
    ) -> GitHubRepository:
        try:
            return GitHubRepository(
                id=payload["id"],
                owner=payload["owner"]["login"],
                name=payload["name"],
                full_name=payload["full_name"],
                private=payload["private"],
                html_url=payload["html_url"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GitHubResponseError() from exc

    @staticmethod
    def _workflow_run_from_payload(
        payload: Any,
    ) -> WorkflowRun:
        try:
            return WorkflowRun(
                id=payload["id"],
                name=payload["name"],
                display_title=payload.get("display_title"),
                status=payload["status"],
                conclusion=payload.get("conclusion"),
                html_url=payload["html_url"],
                created_at=payload.get("created_at"),
                updated_at=payload.get("updated_at"),
                head_branch=payload.get("head_branch"),
                head_sha=payload.get("head_sha"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise GitHubResponseError() from exc

    @classmethod
    def _extract_logs(
        cls,
        archive: bytes,
    ) -> tuple[str, list[str]]:
        """Extract only bounded and safe ZIP members."""
        try:
            with ZipFile(BytesIO(archive)) as zip_file:
                entries = [
                    entry
                    for entry in zip_file.infolist()
                    if not entry.is_dir()
                ]

                if (
                    not entries
                    or len(entries) > cls._max_log_files
                    or sum(
                        entry.file_size
                        for entry in entries
                    ) > MAX_LOG_CHARACTERS
                ):
                    raise GitHubLogSizeError()

                names = [
                    cls._validated_entry_name(entry)
                    for entry in entries
                ]

                chunks = []

                for entry, name in zip(
                    entries,
                    names,
                    strict=True,
                ):
                    chunks.append(
                        f"--- {name} ---\n"
                        f"{cls._read_entry(zip_file, entry)}"
                    )

        except (BadZipFile, OSError, RuntimeError) as exc:
            raise GitHubLogsUnavailableError() from exc

        combined = "\n".join(chunks)

        if not combined.strip() or len(combined) > MAX_LOG_CHARACTERS:
            raise GitHubLogSizeError()

        return combined, names

    @classmethod
    def _validated_entry_name(
        cls,
        entry: ZipInfo,
    ) -> str:
        """Reject unsafe archive member names."""
        name = entry.filename
        path = PurePosixPath(name)

        if (
            not name
            or len(name) > cls._max_log_filename_characters
            or "\\" in name
            or path.is_absolute()
            or ".." in path.parts
            or any(part.endswith(":") for part in path.parts)
            or any(ord(character) < 32 for character in name)
        ):
            raise GitHubLogsUnavailableError()

        return name

    @classmethod
    def _read_entry(
        cls,
        zip_file: ZipFile,
        entry: ZipInfo,
    ) -> str:
        """Read one archive member with independent size checks."""
        if entry.file_size > cls._max_log_file_bytes:
            raise GitHubLogSizeError()

        with zip_file.open(entry) as member:
            content = member.read(
                cls._max_log_file_bytes + 1
            )

        if len(content) > cls._max_log_file_bytes:
            raise GitHubLogSizeError()

        return content.decode(
            "utf-8",
            errors="replace",
        )
