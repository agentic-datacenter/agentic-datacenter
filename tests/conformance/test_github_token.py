"""The token of the automated flows goes over https, to the host it was given to (audit P15)."""

from __future__ import annotations

import http.server
import importlib.util
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("github_api", REPO / "tools/github_api.py")
assert _spec and _spec.loader
github_api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(github_api)


def _redirect(req_url: str, new_url: str) -> urllib.request.Request | None:
    req = urllib.request.Request(req_url, headers={"Authorization": "Bearer secret"})
    return github_api._KeepTheToken().redirect_request(req, None, 302, "Found", {}, new_url)


def test_a_redirect_on_the_same_host_keeps_the_token() -> None:
    new = _redirect("https://api.github.com/a", "https://api.github.com/b")
    assert new is not None and new.get_header("Authorization") == "Bearer secret"


def test_a_redirect_to_another_host_does_not_take_the_token() -> None:
    new = _redirect("https://api.github.com/a", "https://storage.example/b")
    assert new is not None and new.get_header("Authorization") is None
    assert "Authorization" not in new.unredirected_hdrs


def test_a_redirect_to_plain_http_is_refused() -> None:
    with pytest.raises(urllib.error.URLError):
        _redirect("https://api.github.com/a", "http://api.github.com/b")


def test_a_url_that_is_not_https_is_refused_before_anything_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    sent: list[object] = []
    monkeypatch.setattr(github_api._OPENER, "open", lambda *a, **k: sent.append(a))
    with pytest.raises(urllib.error.URLError):
        github_api.request("GET", "http://api.github.com/repos/x")
    assert sent == []


@pytest.fixture
def servers() -> Iterator[tuple[str, list[dict[str, str]]]]:
    """A server that sends a 302 to a second server on another port, which records what it got."""
    seen: list[dict[str, str]] = []

    class Second(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen.append(dict(self.headers))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args: object) -> None:
            pass

    second = http.server.HTTPServer(("127.0.0.1", 0), Second)
    target = f"http://127.0.0.1:{second.server_port}/b"

    class First(Second):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), First)
    for server in (first, second):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{first.server_port}/a", seen
    for server in (first, second):
        server.shutdown()


def test_the_token_never_reaches_the_host_a_redirect_names(
    servers: tuple[str, list[dict[str, str]]],
) -> None:
    start, seen = servers
    # Control: urllib's own redirect handler takes the token to the other host.
    plain = urllib.request.Request(start, headers={"Authorization": "Bearer secret"})
    with urllib.request.urlopen(plain, timeout=10) as response:  # noqa: S310 - local test server
        assert response.read() == b"ok"
    assert seen[-1].get("Authorization") == "Bearer secret"
    # The flows' opener: the redirect is not followed, and nothing reaches the other host.
    seen.clear()
    ours = urllib.request.Request(start, headers={"Authorization": "Bearer secret"})
    with pytest.raises(urllib.error.URLError):
        github_api._OPENER.open(ours, timeout=10)
    assert seen == []


@pytest.mark.parametrize(
    "url",
    [
        "https://example.invalid/artifact",
        "https://api.github.com.example.invalid/artifact",
        "https://api.github.com@example.invalid/artifact",
        "https://api.github.com:444/artifact",
    ],
)
def test_the_first_request_cannot_send_a_github_token_elsewhere(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    sent: list[object] = []
    monkeypatch.setattr(github_api._OPENER, "open", lambda *a, **k: sent.append(a))
    with pytest.raises(urllib.error.URLError):
        github_api.request("GET", url)
    assert sent == []


def test_the_github_api_still_receives_its_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from io import BytesIO

    monkeypatch.delenv("ADC_SEALS_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    sent = []

    def open_request(req: urllib.request.Request, **kwargs: object) -> BytesIO:
        sent.append(req)
        return BytesIO(b"{}")

    monkeypatch.setattr(github_api._OPENER, "open", open_request)
    assert github_api.request("GET", "/repos/x/y") == b"{}"
    assert sent[0].full_url == "https://api.github.com/repos/x/y"
    assert sent[0].get_header("Authorization") == "Bearer test-token"
