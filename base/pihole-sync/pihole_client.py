"""Pi-hole's v6 API, as Python objects.

This is the translation layer. Everything in it is Pi-hole's vocabulary (its
paths, its JSON, its "deny" where the config says "block"), and nothing in it
knows about pihole-config.yaml: it reports what Pi-hole has, as the dataclasses
below, and makes the changes it is asked to. Deciding what to change is
reconcile.py's job.

It is a firebreak: no exception leaves it for a failure talking to Pi-hole.
Every public method returns a `results.Result`, and a failed call's error
carries the HTTP status (None when Pi-hole never answered) for the caller to
decide on. Inside, `_send` catches what `requests` raises for a call that may
work on another attempt, and retries that and the statuses in
`RETRIABLE_STATUSES`. Anything else `requests` raises means the request itself
is wrong (a bad URL, the TLS or proxy setup): a bug, left to the entry point's
catch-all.
"""

import dataclasses
import enum
import json
import time
import urllib.parse
from collections.abc import Callable
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Self

import requests
from logs import error_field, log
from results import Error, Result

if TYPE_CHECKING:  # only for the annotation; the app hands the client its Metrics
    from metrics import Metrics

# Named so Pi-hole's own logs attribute these calls to this syncer.
_USER_AGENT = "pihole-sync"
_AUTH = "/api/auth"
_GRAVITY = "/api/action/gravity"
# Logout runs during shutdown, which after a SIGTERM has 30 seconds before
# Kubernetes kills the pod; it gets one short attempt.
_LOGOUT_TIMEOUT = (2, 5)

# Answers that may be different on another attempt. Not 501 (Not Implemented):
# Pi-hole doesn't support the call at all, and will say so again.
RETRIABLE_STATUSES = frozenset(
    {
        HTTPStatus.REQUEST_TIMEOUT,
        HTTPStatus.TOO_MANY_REQUESTS,
        # Pi-hole busy, or a bug in it: its body's `error.key` says which. Until
        # we know which keys mean which, it is retried, and the key is logged.
        HTTPStatus.INTERNAL_SERVER_ERROR,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
        HTTPStatus.GATEWAY_TIMEOUT,
    }
)

# What `requests` raises for a call that may work on another attempt: refused,
# reset, unresolvable, too slow, or cut off part-way. Pi-hole may be restarting.
# SSLError and ProxyError are ConnectionErrors too, but a retry meets the same
# setup, so they are excluded where these are caught.
_TRANSIENT_EXCEPTIONS = (
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.ChunkedEncodingError,
)


class ListType(enum.StrEnum):
    """Pi-hole's two kinds of adlist."""

    ALLOW = "allow"
    BLOCK = "block"


class DomainType(enum.StrEnum):
    """Pi-hole's two kinds of exact domain. Note "deny", where lists say "block"."""

    ALLOW = "allow"
    DENY = "deny"


@dataclasses.dataclass(frozen=True)
class Group:
    """A Pi-hole group. Other objects refer to it by `id`."""

    id: int
    name: str


@dataclasses.dataclass(frozen=True)
class AdList:
    """An adlist: a URL Pi-hole downloads domains from during a gravity rebuild.

    Attributes:
        domain_count: How many domains the last rebuild loaded from it (Pi-hole's
            `number`). 0 means a rebuild didn't complete for it, which is why it
            is read; None means Pi-hole didn't say.
    """

    address: str
    type: ListType
    groups: tuple[int, ...] = ()
    enabled: bool = True
    comment: str = ""
    domain_count: int | None = None


@dataclasses.dataclass(frozen=True)
class Domain:
    """An exact domain on Pi-hole's allow or deny list."""

    domain: str
    type: DomainType
    groups: tuple[int, ...] = ()
    enabled: bool = True
    comment: str = ""


@dataclasses.dataclass(frozen=True)
class Client:
    """A client Pi-hole recognises, by address, and the groups it belongs to."""

    address: str
    groups: tuple[int, ...] = ()
    comment: str = ""


class PiholeClient:
    """A connection to one Pi-hole.

    Two kinds of session are involved, and the names keep them apart:
      - the Pi-hole session: what `login` gets from Pi-hole, an id (`sid`) sent
        on every call, holding one of Pi-hole's limited seats until `close`;
      - the HTTP session: `self._http`, a `requests.Session`, which keeps the
        TCP connection open between calls and sends the same headers on each.

    Use it as a `with` block, so the Pi-hole session is always closed:

        with PiholeClient(url, password, metrics) as pihole:
            login = pihole.login()
            if login.ok:
                groups = pihole.groups()
    """

    def __init__(
        self,
        url: str,
        password: str,
        metrics: Metrics | None = None,
        *,
        attempts: int = 6,
        retry_delay: float = 2.0,
        timeout: tuple[float, float] = (5, 60),
    ):
        """Set up the client; nothing is sent until `login`.

        Args:
            url: Pi-hole's base URL, such as `http://pihole.dns`.
            password: The web password, or empty when Pi-hole has none.
            metrics: Where each request's latency is recorded; None records nothing.
            attempts: How many times a retriable call is tried before it fails.
            retry_delay: Seconds before the first retry; it doubles each time.
            timeout: Seconds to wait to connect, and then for each read.
        """
        self._url = url.rstrip("/")
        self._password = password
        self._metrics = metrics
        self._attempts = attempts
        self._retry_delay = retry_delay
        self._timeout = timeout
        self._http = requests.Session()
        self._http.headers["User-Agent"] = _USER_AGENT
        self._logged_in = False

    def __enter__(self) -> Self:
        """Return the client for the `with` block; `login` is the caller's first call."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Close the Pi-hole session however the block ended."""
        self.close()

    # ------------------------------------------------------------------
    # The Pi-hole session
    # ------------------------------------------------------------------

    def login(self) -> Result[None]:
        """Start a Pi-hole session, unless Pi-hole has no password and needs none.

        Returns:
            Ok when there is a session, or none is needed. A refused password
            is a failure with status 401.
        """
        log(f"Checking whether Pi-hole at {self._url} needs a password...")
        status, body = self._send("GET", _AUTH)
        if status == HTTPStatus.OK:
            log("Pi-hole has no password: proceeding without a Pi-hole session.")
            return Result(ok=True)
        if status != HTTPStatus.UNAUTHORIZED:  # 401 is the normal answer when a password is set
            return _failure("GET", _AUTH, status, body)

        log("Logging in to Pi-hole...")
        status, body = self._send("POST", _AUTH, json={"password": self._password})
        if status is None or not 200 <= status < 300:
            return _failure("POST", _AUTH, status, body)
        session = body.get("session") if isinstance(body, dict) else None
        sid = session.get("sid") if isinstance(session, dict) and session.get("valid") else None
        if not sid:
            return _failure("POST", _AUTH, status, body, f"expected a valid session, found: {_sample(body)}")
        self._http.headers["X-FTL-SID"] = sid
        self._logged_in = True
        log("Logged in to Pi-hole.")
        return Result(ok=True)

    def close(self) -> None:
        """End the Pi-hole session, then close the HTTP connections. Never fails.

        A Pi-hole session not logged out holds one of Pi-hole's limited seats
        until it expires, and enough of them lock every API user out for a
        while, so a failed logout is a loud warning.
        """
        if self._logged_in:
            status, body = self._send("DELETE", _AUTH, retry=False, timeout=_LOGOUT_TIMEOUT)
            if status is not None and 200 <= status < 300:
                log("Logged out of Pi-hole.")
            else:
                message = "LOGOUT FAILED: the Pi-hole session stays open until it expires, holding one of its seats."
                log(message, warn=True, status=status, **error_field(None, f"answered {status}{_pihole_error(body)}"))
            self._logged_in = False
            self._http.headers.pop("X-FTL-SID", None)
        self._http.close()

    # ------------------------------------------------------------------
    # Groups
    # ------------------------------------------------------------------

    def groups(self) -> Result[list[Group]]:
        """Every group Pi-hole has."""
        return self._read("/api/groups", "groups", lambda g: Group(id=g["id"], name=g["name"]))

    def add_group(self, name: str) -> Result[None]:
        """Create a group, enabled. A group that already exists fails with status 409."""
        return self._write("POST", "/api/groups", json={"name": name, "enabled": True})

    def delete_group(self, name: str) -> Result[None]:
        """Remove a group."""
        return self._write("DELETE", "/api/groups/{name}", name=name)

    # ------------------------------------------------------------------
    # Adlists
    # ------------------------------------------------------------------

    def lists(self, list_type: ListType) -> Result[list[AdList]]:
        """Every adlist of one type."""
        return self._read(
            "/api/lists",
            "lists",
            lambda item: AdList(
                address=item["address"],
                type=list_type,
                groups=tuple(item.get("groups", ())),
                enabled=item.get("enabled", True),
                comment=item.get("comment") or "",
                domain_count=item.get("number"),
            ),
            params={"type": list_type},
        )

    def add_list(self, address: str, list_type: ListType, groups: tuple[int, ...], comment: str) -> Result[None]:
        """Add an adlist, enabled. Its domains load at the next gravity rebuild."""
        return self._write(
            "POST",
            "/api/lists",
            params={"type": list_type},
            json={"address": address, "enabled": True, "groups": list(groups), "comment": comment},
        )

    def update_list(self, adlist: AdList) -> Result[None]:
        """Write an adlist's groups, comment and enabled flag back to Pi-hole."""
        return self._write(
            "PUT",
            "/api/lists/{address}",
            address=adlist.address,
            params={"type": adlist.type},
            json={
                "address": adlist.address,
                "enabled": adlist.enabled,
                "comment": adlist.comment,
                "groups": list(adlist.groups),
            },
        )

    def delete_list(self, address: str, list_type: ListType) -> Result[None]:
        """Remove an adlist."""
        return self._write("DELETE", "/api/lists/{address}", address=address, params={"type": list_type})

    # ------------------------------------------------------------------
    # Exact domains
    # ------------------------------------------------------------------

    def domains(self, domain_type: DomainType) -> Result[list[Domain]]:
        """Every exact domain of one type."""
        return self._read(
            f"/api/domains/{domain_type}/exact",
            "domains",
            lambda item: Domain(
                domain=item["domain"],
                type=domain_type,
                groups=tuple(item.get("groups", ())),
                enabled=item.get("enabled", True),
                comment=item.get("comment") or "",
            ),
        )

    def add_domain(self, domain: str, domain_type: DomainType, groups: tuple[int, ...], comment: str) -> Result[None]:
        """Add an exact domain, enabled."""
        return self._write(
            "POST",
            f"/api/domains/{domain_type}/exact",
            json={"domain": domain, "enabled": True, "groups": list(groups), "comment": comment},
        )

    def update_domain(self, domain: Domain) -> Result[None]:
        """Write a domain's groups, comment and enabled flag back to Pi-hole."""
        return self._write(
            "PUT",
            f"/api/domains/{domain.type}/exact/{{domain}}",
            domain=domain.domain,
            json={
                "domain": domain.domain,
                "enabled": domain.enabled,
                "comment": domain.comment,
                "groups": list(domain.groups),
            },
        )

    def delete_domain(self, domain: str, domain_type: DomainType) -> Result[None]:
        """Remove an exact domain."""
        return self._write("DELETE", f"/api/domains/{domain_type}/exact/{{domain}}", domain=domain)

    # ------------------------------------------------------------------
    # Clients
    # ------------------------------------------------------------------

    def clients(self) -> Result[list[Client]]:
        """Every client Pi-hole has a record for."""
        return self._read(
            "/api/clients",
            "clients",
            lambda item: Client(
                address=item["client"], groups=tuple(item.get("groups", ())), comment=item.get("comment") or ""
            ),
        )

    def add_client(self, address: str, groups: tuple[int, ...], comment: str) -> Result[None]:
        """Add a client by address."""
        return self._write("POST", "/api/clients", json={"client": address, "groups": list(groups), "comment": comment})

    def update_client(self, client: Client) -> Result[None]:
        """Write a client's groups and comment back to Pi-hole."""
        return self._write(
            "PUT",
            "/api/clients/{address}",
            address=client.address,
            json={"client": client.address, "comment": client.comment, "groups": list(client.groups)},
        )

    def delete_client(self, address: str) -> Result[None]:
        """Remove a client."""
        return self._write("DELETE", "/api/clients/{address}", address=address)

    # ------------------------------------------------------------------
    # Gravity
    # ------------------------------------------------------------------

    def run_gravity(self) -> Result[None]:
        """Rebuild Pi-hole's gravity database, logging its progress as it streams.

        It takes minutes, and is tried once: a retry is a new run, which the
        caller arranges.

        Returns:
            Ok when the rebuild finished. A failure when it couldn't start, Pi-hole
            refused it, or it went five minutes without a line of output.
        """
        log("--- Running gravity update (may take several minutes) ---")
        started = time.monotonic()
        status = None
        try:
            # The read timeout is per line: a slow list download can be silent for minutes.
            with self._http.post(self._url + _GRAVITY, stream=True, timeout=(self._timeout[0], 300)) as response:
                status = response.status_code
                if not 200 <= status < 300:
                    return self._gravity_done(started, status, _failure("POST", _GRAVITY, status, response.text))
                for line in response.iter_lines():
                    log(f"gravity: {line.decode('utf-8', errors='replace').rstrip()}")
        except requests.exceptions.SSLError, requests.exceptions.ProxyError:
            raise  # see _TRANSIENT_EXCEPTIONS: the setup is wrong, a bug for the catch-all
        except _TRANSIENT_EXCEPTIONS as exc:
            # Cut off or silent part-way: the rebuild didn't finish, whatever the headers said.
            failure = _failure("POST", _GRAVITY, None, None, f"{type(exc).__name__}: {exc}")
            return self._gravity_done(started, None, failure)
        log(f"Gravity update complete ({time.monotonic() - started:.0f}s).")
        return self._gravity_done(started, status, Result(ok=True))

    def _gravity_done(self, started: float, status: int | None, result: Result[None]) -> Result[None]:
        """Record the rebuild's latency sample, and pass its result on."""
        if self._metrics:
            label = "error" if status is None else str(status)
            self._metrics.record_request("POST", _GRAVITY, label, time.monotonic() - started)
        return result

    # ------------------------------------------------------------------
    # Every request
    # ------------------------------------------------------------------

    def _read[T](
        self, route: str, key: str, build: Callable[[dict[str, Any]], T], params: dict[str, str] | None = None
    ) -> Result[list[T]]:
        """GET a list of objects, and turn each into a dataclass.

        Args:
            route: The path, such as `/api/groups`.
            key: Where Pi-hole puts the list in its answer, such as "groups".
            build: Makes one dataclass from one item of the list.
            params: The query string.
        """
        status, body = self._send("GET", route, params=params)
        if status != HTTPStatus.OK:
            return _failure("GET", route, status, body)
        items, problem = _parse_items(body, key, build)
        if problem:
            return _failure("GET", route, status, body, problem)
        return Result(ok=True, value=items)

    def _write(self, method: str, route: str, **request: Any) -> Result[None]:
        """Make one change; ok when Pi-hole answers 2xx. `request` is passed to `_send`."""
        status, body = self._send(method, route, **request)
        if status is None or not 200 <= status < 300:
            return _failure(method, route, status, body)
        return Result(ok=True)

    def _send(
        self,
        method: str,
        route: str,
        *,
        params: dict[str, str] | None = None,
        json: Any = None,
        retry: bool = True,
        timeout: tuple[float, float] | None = None,
        **names: str,
    ) -> tuple[int | None, Any]:
        """Make one call to Pi-hole's API, retrying what may work on another attempt.

        Each attempt is logged before it is sent and once it has an answer, and
        records a latency sample. An attempt that will be retried, or the last
        one when no attempt got a usable answer, is a warning; any other answer
        is logged as it came, and judging it is the caller's job.

        Args:
            method: The HTTP method.
            route: The path as a template, such as `/api/groups/{name}`. It is
                the metric label, so a name never becomes a series of its own.
            params: The query string.
            json: The body, sent as JSON.
            retry: False for a call tried once, such as logging out on shutdown;
                otherwise it is tried up to the client's `attempts`.
            timeout: Overrides the client's timeout.
            **names: The values for the template's placeholders. Each is
                URL-quoted, since a list's address is itself a URL.

        Returns:
            The HTTP status, None when Pi-hole never answered; and the body: the
            parsed JSON, the text when it isn't JSON, or None when it's empty.
        """
        path = route.format(**{k: urllib.parse.quote(v, safe="") for k, v in names.items()})
        shown = f"{path}?{urllib.parse.urlencode(params)}" if params else path
        attempts = self._attempts if retry else 1
        # Our own loop, not urllib3's Retry mounted on the HTTP session: Retry runs
        # every attempt and backoff sleep inside one request() call, so the histogram
        # would time the retries rather than Pi-hole, and each attempt's status and
        # log line would be lost. The OTLP exporter retries for itself.
        for attempt in range(1, attempts + 1):
            if attempt > 1:
                delay = self._retry_delay * 2 ** (attempt - 2)
                log(f"Waiting {delay:g}s before retrying {method} {shown}.", method=method, path=shown, delay_s=delay)
                time.sleep(delay)
            log(f"{method} {shown}: attempt {attempt} of {attempts}.", method=method, path=shown, attempt=attempt)
            started = time.monotonic()
            status, body, exception = None, None, None
            try:
                response = self._http.request(
                    method, self._url + path, params=params, json=json, timeout=timeout or self._timeout
                )
            except requests.exceptions.SSLError, requests.exceptions.ProxyError:
                raise  # see _TRANSIENT_EXCEPTIONS: the setup is wrong, a bug for the catch-all
            except _TRANSIENT_EXCEPTIONS as exc:
                exception = exc
            else:
                status = response.status_code
                try:
                    body = response.json() if response.content else None
                except requests.exceptions.JSONDecodeError:
                    body = response.text  # kept, so whoever reads it can say what was found
            seconds = time.monotonic() - started
            if self._metrics:
                self._metrics.record_request(method, route, "error" if status is None else str(status), seconds)

            transient = status is None or status in RETRIABLE_STATUSES
            retrying = transient and attempt < attempts
            fields = {
                "method": method,
                "path": shown,
                "status": "error" if status is None else status,
                "duration_ms": round(seconds * 1000),
                "attempt": attempt,
            }
            if not transient:
                log(f"{method} {shown} answered {status}{_pihole_error(body)}.", **fields)
                return status, body
            reason = (
                f"{type(exception).__name__}: {exception}" if exception else f"answered {status}{_pihole_error(body)}"
            )
            retry_field = {"iteration": attempt, "max_iterations": attempts} if retrying else None
            log(
                f"{method} {shown} failed: {reason}",
                warn=True,
                **fields,
                **error_field(None, reason, retry=retry_field),
            )
            if not retrying:
                return status, body
        return None, None  # not reached: the last attempt always returns


def _failure(method: str, route: str, status: int | None, body: Any, problem: str | None = None) -> Result[Any]:
    """A failed `Result` for one call, saying what Pi-hole answered.

    Args:
        method: The HTTP method.
        route: The path template.
        status: The HTTP status, or None when Pi-hole never answered.
        body: What Pi-hole answered with, for its own error message.
        problem: What was wrong with an answer that had the right status, such
            as the shape of its JSON.
    """
    if problem:
        message = f"{method} {route}: {problem}"
    elif status is None:
        message = f"{method} {route}: Pi-hole did not answer"
    else:
        message = f"{method} {route} answered {status}{_pihole_error(body)}"
    return Result(ok=False, errors=(Error(None, message, status=status, context={"method": method, "route": route}),))


def _parse_items[T](body: Any, key: str, build: Callable[[dict[str, Any]], T]) -> tuple[list[T] | None, str | None]:
    """Turn the list under `body[key]` into dataclasses, or say exactly what was wrong.

    Returns:
        The objects and None; or None and what was expected, with a sample of
        what was found instead.
    """
    items = body.get(key) if isinstance(body, dict) else None
    if not isinstance(items, list):
        return None, f"expected a list under '{key}', found: {_sample(body)}"
    parsed = []
    for item in items:
        try:
            parsed.append(build(item))
        except KeyError as exc:
            return None, f"expected field {exc} in an item of '{key}', found: {_sample(item)}"
        except TypeError:  # the item isn't an object, so it can't be indexed by name
            return None, f"expected an object in '{key}', found: {_sample(item)}"
    return parsed, None


def _pihole_error(body: Any) -> str:
    """Pi-hole's own reason for an error answer, as " (key: message)", or "" when it gave none."""
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return ""
    return f" ({error.get('key')}: {error.get('message')})"


def _sample(value: Any) -> str:
    """The start of a value as JSON, short enough for a log line."""
    return json.dumps(value, default=str)[:200]
