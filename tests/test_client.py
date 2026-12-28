from __future__ import annotations

import threading
import time
import urllib.error
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from calibre_babelio.client import (
    _DEFAULT_USER_AGENT,
    _SHARED_REQUEST_STATE,
    BabelioClient,
    ConnectionResult,
    ConnectionStatus,
    _full_resolution_url,
    _SharedRequestState,
)
from calibre_babelio.errors import BabelioBlocked, BabelioTokenMissing, CircuitBreakerOpen

if TYPE_CHECKING:
    import os
    from collections.abc import Mapping

_COVER_URL = "https://www.babelio.com/couv/CVT_CVT_Autre-Monde-Tome-5--Oz_6607.jpg"


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body


class FakeBrowser:
    def __init__(
        self, body: bytes = b"", *, final_url: str = "", error: Exception | None = None
    ) -> None:
        self._body = body
        self._final_url = final_url
        self._error = error
        self.user_agent: str | None = None
        self.headers: dict[str, str] = {}
        self.cookies: list[tuple[str, str, str]] = []
        self.cleared_cookies: list[tuple[str, str]] = []
        self.opened: list[str] = []

    def set_user_agent(self, newval: str) -> None:
        self.user_agent = newval

    def set_header(self, header: str, value: str) -> None:
        self.headers[header] = value

    def set_simple_cookie(self, name: str, value: str, domain: str, path: str = "/") -> None:
        self.cookies.append((name, value, domain))

    def clear_cookie(self, name: str, domain: str, path: str = "/") -> None:
        self.cleared_cookies.append((name, domain))

    def open(
        self,
        url: str,
        data: bytes | None = None,
        timeout: float = 30.0,
        headers: Mapping[str, str] | None = None,
    ) -> FakeResponse:
        self.opened.append(url)
        if self._error is not None:
            raise self._error
        return FakeResponse(self._body)

    def geturl(self) -> str:
        return self._final_url


def _client(browser: FakeBrowser, *, cookie: str = "token", **kwargs: object) -> BabelioClient:
    kwargs.setdefault("_shared", _SharedRequestState())
    kwargs.setdefault("min_interval", 0.0)
    return BabelioClient(browser, cookie, "UA/1.0", **kwargs)  # type: ignore[arg-type]


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example", code, "blocked", {}, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://m.media-amazon.com/I/51abc._SX318_BO1,204,203,200_.jpg",
            "https://m.media-amazon.com/I/51abc.jpg",
        ),
        (
            "https://m.media-amazon.com/I/51abc._SY475_.jpg",
            "https://m.media-amazon.com/I/51abc.jpg",
        ),
        (_COVER_URL, _COVER_URL),
        ("https://www.babelio.com/couv/plain.jpg", "https://www.babelio.com/couv/plain.jpg"),
    ],
)
def test_full_resolution_url(url: str, expected: str) -> None:
    assert _full_resolution_url(url) == expected


def test_fetch_image_returns_body_and_sets_auth_headers() -> None:
    browser = FakeBrowser(b"\x89PNG-bytes", final_url=_COVER_URL)
    client = _client(browser)

    data = client.fetch_image(_COVER_URL, timeout=5.0)

    assert data == b"\x89PNG-bytes"
    assert browser.opened == [_COVER_URL]
    assert browser.user_agent == "UA/1.0"
    assert ("jstsToken", "token", "www.babelio.com") in browser.cookies


def test_fetch_image_strips_amazon_size_suffix() -> None:
    browser = FakeBrowser(b"img")
    client = _client(browser)

    client.fetch_image("https://m.media-amazon.com/I/51abc._SX318_.jpg")

    assert browser.opened == ["https://m.media-amazon.com/I/51abc.jpg"]


def test_fetch_image_403_raises_blocked() -> None:
    browser = FakeBrowser(error=_http_error(403))
    client = _client(browser)

    with pytest.raises(BabelioBlocked):
        client.fetch_image(_COVER_URL)


@pytest.mark.parametrize("cookie", ["", "   "])
def test_blank_token_sends_the_request_without_a_token_cookie(cookie: str) -> None:
    browser = FakeBrowser(b"img")
    client = _client(browser, cookie=cookie)

    assert client.fetch_image(_COVER_URL) == b"img"

    assert browser.opened == [_COVER_URL]
    assert browser.cookies == []
    assert browser.cleared_cookies == [("jstsToken", "www.babelio.com")]


def test_configured_token_is_sent_trimmed() -> None:
    browser = FakeBrowser(b"img")

    _client(browser, cookie=" token\n")

    assert browser.cookies == [("jstsToken", "token", "www.babelio.com")]


def test_blank_user_agent_falls_back_to_the_default() -> None:
    browser = FakeBrowser(b"img")

    BabelioClient(browser, "token", " ", _shared=_SharedRequestState())

    assert browser.user_agent == _DEFAULT_USER_AGENT


def test_block_without_a_token_raises_token_missing() -> None:
    client = _client(FakeBrowser(error=_http_error(403)), cookie="")

    with pytest.raises(BabelioTokenMissing):
        client.fetch_image(_COVER_URL)


def test_blocks_without_a_token_trip_the_circuit_breaker(tmp_path: Path) -> None:
    browser = FakeBrowser(error=_http_error(403))
    client = _client(browser, cookie="", lockfile_path=tmp_path / "circuit.lock", block_threshold=2)

    for _ in range(2):
        with pytest.raises(BabelioTokenMissing):
            client.fetch_image(_COVER_URL)

    with pytest.raises(CircuitBreakerOpen):
        client.fetch_image(_COVER_URL)
    assert len(browser.opened) == 2


def test_fetch_image_non_403_http_error_propagates() -> None:
    browser = FakeBrowser(error=_http_error(500))
    client = _client(browser)

    with pytest.raises(urllib.error.HTTPError):
        client.fetch_image(_COVER_URL)


def test_fetch_image_open_circuit_blocks_request(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    lockfile.touch()
    browser = FakeBrowser(b"img")
    client = _client(
        browser,
        lockfile_path=lockfile,
        cooldown=3600.0,
        _now_wall=lambda: lockfile.stat().st_mtime + 60.0,
    )

    with pytest.raises(CircuitBreakerOpen):
        client.fetch_image(_COVER_URL)
    assert browser.opened == []


def test_get_full_summary_posts_to_ajax_endpoint() -> None:
    browser = FakeBrowser(b"<p>full r\xe9sum\xe9</p>", final_url="https://final")
    client = _client(browser)

    result = client.get_full_summary(1, 918135, "https://ref")

    assert result.body == b"<p>full r\xe9sum\xe9</p>"
    assert browser.opened == ["https://www.babelio.com/aj_voir_plus_a.php"]


def test_get_author_bibliography_fetches_the_path_on_babelio() -> None:
    browser = FakeBrowser(b"<html>biblio</html>", final_url="https://final")
    client = _client(browser)

    result = client.get_author_bibliography("/auteur/Maxime-Chattam/2038/bibliographie")

    assert result.body == b"<html>biblio</html>"
    assert browser.opened == ["https://www.babelio.com/auteur/Maxime-Chattam/2038/bibliographie"]


@pytest.mark.parametrize(("jitter", "expected_sleep"), [(0.0, 0.8), (0.5, 1.4), (1.0, 2.0)])
def test_rate_limit_waits_between_one_and_two_minimum_intervals(
    tmp_path: Path, jitter: float, expected_sleep: float
) -> None:
    sleeps: list[float] = []
    clock_values = iter([0.4, 1.0])
    client = _client(
        FakeBrowser(b"img"),
        min_interval=1.2,
        lockfile_path=tmp_path / "circuit.lock",
        _clock=lambda: next(clock_values),
        _sleep=sleeps.append,
        _jitter=lambda: jitter,
    )

    client.fetch_image(_COVER_URL)

    assert sleeps == [pytest.approx(expected_sleep)]


def test_delays_vary_by_default_and_never_drop_below_the_minimum(tmp_path: Path) -> None:
    sleeps: list[float] = []
    client = _client(
        FakeBrowser(b"img"),
        min_interval=1.2,
        lockfile_path=tmp_path / "circuit.lock",
        _clock=lambda: 0.0,
        _sleep=sleeps.append,
    )

    for _ in range(20):
        client.fetch_image(_COVER_URL)

    assert len(set(sleeps)) > 1
    assert all(1.2 <= sleep <= 2.4 for sleep in sleeps)


def test_expired_circuit_lockfile_is_removed_and_request_proceeds(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    lockfile.touch()
    browser = FakeBrowser(b"img")
    client = _client(
        browser,
        lockfile_path=lockfile,
        cooldown=3600.0,
        _now_wall=lambda: lockfile.stat().st_mtime + 7200.0,
    )

    client.fetch_image(_COVER_URL)

    assert not lockfile.exists()
    assert browser.opened == [_COVER_URL]


def test_repeated_blocks_trip_the_circuit_breaker(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    browser = FakeBrowser(error=_http_error(403))
    client = _client(browser, lockfile_path=lockfile, block_threshold=2)

    for _ in range(2):
        with pytest.raises(BabelioBlocked):
            client.fetch_image(_COVER_URL)

    assert lockfile.exists()
    with pytest.raises(CircuitBreakerOpen):
        client.fetch_image(_COVER_URL)


def test_blocks_are_counted_across_clients(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    shared = _SharedRequestState()
    browser = FakeBrowser(error=_http_error(403))

    for _ in range(3):
        with pytest.raises(BabelioBlocked):
            _client(browser, lockfile_path=lockfile, _shared=shared).search("test")

    with pytest.raises(CircuitBreakerOpen):
        _client(browser, lockfile_path=lockfile, _shared=shared).search("test")
    assert len(browser.opened) == 3


def test_success_from_another_client_resets_the_block_count(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    shared = _SharedRequestState()
    blocked = _client(
        FakeBrowser(error=_http_error(403)),
        lockfile_path=lockfile,
        block_threshold=2,
        _shared=shared,
    )
    accepted = _client(FakeBrowser(b"ok"), lockfile_path=lockfile, _shared=shared)

    with pytest.raises(BabelioBlocked):
        blocked.search("test")
    accepted.search("test")
    with pytest.raises(BabelioBlocked):
        blocked.search("test")

    assert not lockfile.exists()


def test_external_cover_hosts_do_not_affect_the_block_count(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    shared = _SharedRequestState()
    external_url = "https://m.media-amazon.com/I/51abc.jpg"
    blocked = _client(
        FakeBrowser(error=_http_error(403)),
        lockfile_path=lockfile,
        block_threshold=2,
        _shared=shared,
    )
    accepted = _client(FakeBrowser(b"img"), lockfile_path=lockfile, _shared=shared)

    for _ in range(2):
        with pytest.raises(urllib.error.HTTPError):
            blocked.fetch_image(external_url)
    assert not lockfile.exists()

    with pytest.raises(BabelioBlocked):
        blocked.search("test")
    accepted.fetch_image(external_url)
    with pytest.raises(BabelioBlocked):
        blocked.search("test")
    assert lockfile.exists()


def test_requests_queued_behind_the_tripping_block_are_refused(tmp_path: Path) -> None:
    shared = _SharedRequestState()
    browser = FakeBrowser(error=_http_error(403))
    client = _client(
        browser, lockfile_path=tmp_path / "circuit.lock", block_threshold=1, _shared=shared
    )
    errors: list[Exception] = []

    def fetch() -> None:
        try:
            client.search("test")
        except (BabelioBlocked, CircuitBreakerOpen) as exc:
            errors.append(exc)

    threads = [threading.Thread(target=fetch) for _ in range(4)]
    with shared.request_lock:
        for thread in threads:
            thread.start()
        time.sleep(0.05)
    for thread in threads:
        thread.join()

    assert len(browser.opened) == 1
    assert sum(isinstance(error, CircuitBreakerOpen) for error in errors) == 3


def test_passing_connection_test_closes_an_open_circuit(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    lockfile.touch()
    browser = FakeBrowser(b"ok")
    client = _client(browser, lockfile_path=lockfile)

    assert client.test_connection().ok

    client.fetch_image(_COVER_URL)
    assert not lockfile.exists()
    assert browser.opened[-1] == _COVER_URL


def test_failing_connection_test_keeps_the_circuit_open(tmp_path: Path) -> None:
    lockfile = tmp_path / "circuit.lock"
    lockfile.touch()
    client = _client(FakeBrowser(error=_http_error(403)), lockfile_path=lockfile)

    assert not client.test_connection().ok

    assert lockfile.exists()


def test_connection_ok() -> None:
    client = _client(FakeBrowser(b"<html></html>", final_url=f"{_COVER_URL}"))

    result = client.test_connection()

    assert result.status is ConnectionStatus.OK
    assert result.ok
    assert result.detail == ""


def test_connection_without_a_token_is_ok_when_babelio_accepts_it() -> None:
    assert _client(FakeBrowser(b"ok"), cookie="").test_connection().ok


def test_connection_blocked_without_a_token_returns_token_missing() -> None:
    result = _client(FakeBrowser(error=_http_error(403)), cookie="").test_connection()

    assert result.status is ConnectionStatus.TOKEN_MISSING
    assert not result.ok


def test_connection_blocked_returns_token_expired() -> None:
    client = _client(FakeBrowser(error=_http_error(403)))

    result = client.test_connection()

    assert result.status is ConnectionStatus.TOKEN_EXPIRED
    assert not result.ok


def test_connection_unexpected_error_returns_error_status() -> None:
    client = _client(FakeBrowser(error=_http_error(500)))

    result = client.test_connection()

    assert result.status is ConnectionStatus.ERROR
    assert not result.ok
    assert result.detail  # raw exception text preserved for display


@pytest.mark.parametrize(
    ("status", "expected_ok"),
    [
        (ConnectionStatus.OK, True),
        (ConnectionStatus.TOKEN_MISSING, False),
        (ConnectionStatus.TOKEN_EXPIRED, False),
        (ConnectionStatus.CIRCUIT_OPEN, False),
        (ConnectionStatus.ERROR, False),
    ],
)
def test_connection_result_ok_tracks_status(status: ConnectionStatus, expected_ok: bool) -> None:
    assert ConnectionResult(status).ok is expected_ok


class RaceDetectingBrowser(FakeBrowser):
    """Test double that records whether any two `open()` calls overlap in time."""

    def __init__(self) -> None:
        super().__init__()
        self._counter_lock = threading.Lock()
        self._in_flight = 0
        self.concurrent_seen = False
        self._current_url = ""

    def open(
        self,
        url: str,
        data: bytes | None = None,
        timeout: float = 30.0,
        headers: Mapping[str, str] | None = None,
    ) -> FakeResponse:
        with self._counter_lock:
            self._in_flight += 1
            if self._in_flight > 1:
                self.concurrent_seen = True
        self.opened.append(url)
        self._current_url = url
        time.sleep(0.005)  # widen the window so an unsynchronized caller would interleave here
        with self._counter_lock:
            self._in_flight -= 1
        return FakeResponse(b"")

    def geturl(self) -> str:
        return self._current_url


def test_clients_share_request_state_by_default() -> None:
    first = BabelioClient(FakeBrowser(), "token", "UA/1.0")
    second = BabelioClient(FakeBrowser(), "token", "UA/1.0")

    assert first._shared is second._shared is _SHARED_REQUEST_STATE


class VanishingLockfile(Path):
    """Simulates the lockfile being unlinked by another thread mid-check."""

    def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
        raise FileNotFoundError(str(self))


def test_check_circuit_tolerates_lockfile_vanishing(tmp_path: Path) -> None:
    browser = FakeBrowser(b"img")
    client = _client(browser, lockfile_path=VanishingLockfile(tmp_path / "circuit.lock"))

    client.fetch_image(_COVER_URL)

    assert browser.opened == [_COVER_URL]


def test_concurrent_fetches_are_serialized() -> None:
    browser = RaceDetectingBrowser()
    client = _client(browser)
    ids = [f"Book-{n}/{n}" for n in range(8)]
    results: dict[str, str] = {}
    results_lock = threading.Lock()

    def fetch(babelio_id: str) -> None:
        result = client.get_book_page(babelio_id)
        with results_lock:
            results[babelio_id] = result.final_url

    threads = [threading.Thread(target=fetch, args=(i,)) for i in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not browser.concurrent_seen
    for babelio_id in ids:
        assert results[babelio_id].endswith(f"/livres/{babelio_id}")


def test_concurrent_fetches_across_clients_are_serialized() -> None:
    browser = RaceDetectingBrowser()
    shared = _SharedRequestState()
    clients = [_client(browser, _shared=shared) for _ in range(2)]
    ids = [f"Book-{n}/{n}" for n in range(8)]

    threads = [
        threading.Thread(target=clients[n % 2].get_book_page, args=(babelio_id,))
        for n, babelio_id in enumerate(ids)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not browser.concurrent_seen
    assert len(browser.opened) == len(ids)
