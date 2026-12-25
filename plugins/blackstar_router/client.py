"""The router's contract, version 1, as the plugin calls it (the service's side: the router's /api/v1).

One client for a visitor and a key holder alike. A visitor keeps the token the service gave it in its first draft's answer and
sends it in X-Router-Visitor (v1 never reads the site's cookies); a key holder sends its key. Every refusal is a code and a
sentence (RouterError): the plugin acts on the codes it knows and shows the sentence of any other, so a refusal invented after
this plugin was released still reads right.

The client builds every address itself from the host it was made with: it never requests an address taken from an answer, and
never follows a redirect (a 3xx is a refusal), so the key and the board go to that host and nowhere else.

Standard library only (urllib): the plugin's environment installs nothing it doesn't need, and a slow or failed call never
blocks KiCad, because the plugin runs in its own process and calls this from a thread of its own.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from . import VERSION

ROUTER_HOST = "https://router.blackstar.inc"
# The plugin's name and version as the service records it on the boards it starts (X-Router-Client; the service takes
# [A-Za-z0-9][A-Za-z0-9._/+ -]{0,63}).
CLIENT_NAME = f"BlackstarRouter-KiCad/{VERSION}"
CLIENT_HEADER = "X-Router-Client"
# The routed board's length as the router states it beside the edge's own framing (the edge may send it chunked, without Content-Length).
BOARD_BYTES_HEADER = "X-Board-Bytes"
VISITOR_HEADER = "X-Router-Visitor"
# The most the plugin waits on one answer's "try again in" (seconds), whatever it asks.
MAX_RETRY_AFTER_S = 120
# A key as the router's key page makes one. Anything else is refused here, before it is sent anywhere.
KEY_SHAPE = re.compile(r"^brk_[A-Za-z0-9_-]{16,128}$")
# A visitor token as the service gives one: sent back only while it has that shape.
VISITOR_SHAPE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")

# No single read waits longer than this; a whole call also has a deadline (below), so a slow drip can't hold it forever.
READ_TIMEOUT_S = 30
# A call that moves no board: its whole answer within this.
CALL_DEADLINE_S = 120
# A board's upload or download: this, plus its bytes at the slowest rate the plugin waits for.
TRANSFER_BASE_S = 120
TRANSFER_MIN_RATE = 16 * 1024
# A step of a board's send that the router did not answer is sent again, this often and this long after: an update of the router
# ends the calls it is taking, for a second or two.
SEND_AGAIN_TIMES = 2
SEND_AGAIN_S = 3
# A page of the edge's own after this long with nothing sent was held there for the edge's whole wait of 15 s, the router being down, or
# a file's last bytes were still on a slow line when an update cut it: the router is asked, and the step is sent again only where it
# answers. The edge holds the question for its 15 s too, so it has longer than that.
HELD_S = 10
ASK_S = 20
# Sent and read in pieces of this size, so Cancel is noticed between them and progress can be shown.
CHUNK = 256 * 1024
# The most of a JSON answer read, and of a routed board (the service caps a result at 116 MB).
MAX_ANSWER_BYTES = 4 * 1024 * 1024
MAX_BOARD_BYTES = 128 * 1024 * 1024
# The least a routed board can be: KiCad writes its version, generator, general, paper, layers and setup before any item.
MIN_BOARD_BYTES = 200

# The service's codes the plugin acts on. Any other is shown by its sentence.
TERMS_NEEDED = "terms-needed"
TERMS_CHANGED = "terms-changed"
DAY_USED = "day-used"
SIGN_IN_NEEDED = "sign-in-needed"
SLOW_DOWN = "slow-down"
KEY = "key"
KEY_ONLY = "key-only"
NOT_READY = "not-ready"
NO_RESULT = "no-result"
UPLOAD_GONE = "upload-gone"
UPLOAD_ARRIVING = "upload-arriving"
FINISHED = "finished"
# The plugin's own codes, for what never reached the service or came back wrong.
NETWORK = "network"
TLS = "tls"
REDIRECT = "redirect"
UNEXPECTED_ANSWER = "unexpected-answer"
CUT_OFF = "cut-off"
TOO_SLOW = "too-slow"
KEY_SHAPE_WRONG = "key-shape"
BOARD_TOO_LARGE = "board-too-large"
UNSENDABLE = "unsendable"
# An answer from the edge in front of the router (Cloudflare), not from the router: its own page, not v1's shape.
EDGE = "edge"

# A bare status is read as one of these when the answer isn't v1's shape (a proxy's page in front of the service), so every
# refusal still has a code: the same words the v1 answers use. A code the answer gives is never overridden by this table.
_STATUS_CODES = {
    400: "bad-request",
    401: KEY,
    403: "forbidden",
    404: "not-found",
    405: "method",
    409: NOT_READY,
    410: "gone",
    413: "too-large",
    415: "not-a-board-file",
    429: SLOW_DOWN,
    503: "busy",
}


# What to say where an answer carries no words of the router's own (an upload the edge cut off mid-way, say): by its status,
# never "try again" where trying again gives the same answer.
FALLBACK = {
    413: (
        "The router refused the board's files as larger than it takes (413). "
        "Trying again sends the same files: remove what the board doesn't need, or update the plugin if it keeps happening."
    ),
}


def _status_code(status: int) -> str:
    if 300 <= status < 400:
        return REDIRECT
    return _STATUS_CODES.get(status, "server" if status >= 500 else "bad-request")


class RouterError(Exception):
    """A call the router refused or could not answer: `code` (the service's, or one of the plugin's own above), the sentence
    to show, and what the code needs."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 0,
        retry_after_seconds: int | None = None,
        resets_at: str | None = None,
        sign_in: bool = False,
        extra: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retry_after_seconds = retry_after_seconds
        self.resets_at = resets_at
        self.sign_in = sign_in
        self.extra = extra or {}

    def __reduce__(self):
        return (RouterError, (self.code, self.message, self.status, self.retry_after_seconds, self.resets_at, self.sign_in, self.extra))

    def __str__(self) -> str:
        return self.message


def passing(e: "RouterError") -> bool:
    """Whether a failure is one that passes (the network, a slow or cut answer, the edge's own page, a busy or failing server, a
    slow-down): asked again, not given up on. A refusal of the router's own (a code it chose) is never asked again."""
    return e.code in (NETWORK, TOO_SLOW, CUT_OFF, EDGE, SLOW_DOWN, "busy", "server")


class Cancelled(Exception):
    """The person pressed Cancel while a call was going."""


def _unexpected(what: str) -> RouterError:
    return RouterError(UNEXPECTED_ANSWER, f"The router's answer could not be read ({what}). Update the plugin, or try again in a moment.")


def _too_slow() -> RouterError:
    return RouterError(TOO_SLOW, "The connection to the router is too slow to finish. Try again on a faster connection.")


def _deadline(size: int) -> float:
    return time.monotonic() + TRANSFER_BASE_S + size / TRANSFER_MIN_RATE


def _error_from(status: int, body: bytes, retry_after: str | None) -> RouterError:
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        data = None
    err = data.get("error") if isinstance(data, dict) else None
    retry = min(int(retry_after), MAX_RETRY_AFTER_S) if retry_after and retry_after.isdigit() else None
    if isinstance(err, dict) and data.get("version") == 1:
        code = err.get("code")
        message = err.get("message")
        wait = err.get("retry_after_seconds")
        resets = err.get("resets_at")
        return RouterError(
            code=code if isinstance(code, str) and code else _status_code(status),
            message=message if isinstance(message, str) and message else f"The router refused the request ({status}).",
            status=status,
            retry_after_seconds=max(0, min(wait, MAX_RETRY_AFTER_S)) if isinstance(wait, int) and not isinstance(wait, bool) else retry,
            resets_at=resets if isinstance(resets, str) else None,
            sign_in=err.get("sign_in") is True,
            extra={k: v for k, v in err.items() if k not in {"code", "message"}},
        )
    if 300 <= status < 400:
        message = "The router answered with a move to another address, which the plugin does not follow. Update the plugin."
    elif status == 403 or status >= 500 or isinstance(err, dict):
        # (not the router's own answer: every answer of the router's is v1's shape. The edge in front of it printed this.)
        printed = " ".join(body.decode("utf-8", "replace").split())[:120]
        said = f': "{printed}"' if printed and not printed.startswith(("<", "{", "[")) else ""
        if 520 <= status < 530 or status in (502, 503, 504):
            message = f"The router is not answering behind its edge ({status}{said}). Try again in a few minutes."
        else:
            message = (
                f"The router's edge refused this request ({status}{said}). "
                "Try again in a few minutes; if it keeps happening, update the plugin."
            )
        return RouterError(code=EDGE, message=message, status=status, retry_after_seconds=retry)
    else:
        message = err if isinstance(err, str) and err else FALLBACK.get(status, f"The router answered {status}. Try again in a moment.")
    return RouterError(code=_status_code(status), message=message, status=status, retry_after_seconds=retry)


def check_host(host: str) -> str:
    """A router's address the plugin may talk to: https, or plain http on this computer alone (a router run for testing)."""
    u = urllib.parse.urlsplit(host)
    loopback = u.hostname in ("localhost", "127.0.0.1", "::1")
    if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and not loopback) or u.path not in ("", "/"):
        raise ValueError(f"{host!r} is not a router address the plugin talks to: https://…, or http:// on this computer alone.")
    if u.query or u.fragment or u.username or u.password:
        raise ValueError(f"{host!r} is not a router address the plugin talks to: no query, fragment or user.")
    return f"{u.scheme}://{u.netloc}"


@dataclass(frozen=True)
class Credentials:
    """Who the plugin is to the router: a key (from the person's key page), else the visitor token it was given."""

    key: str | None = None
    visitor: str | None = None

    def __repr__(self) -> str:
        return f"Credentials(key={'…' if self.key else None}, visitor={'…' if self.visitor else None})"


@dataclass(frozen=True)
class Terms:
    """The Terms in force as the router names them: `version`, opaque, sent back unread at the draft and the start (the answer's
    terms_date: "2026-12-13.apps" while the router's app sign-in is on); `shown`, the day a window prints (terms_shown)."""

    version: str
    shown: str
    terms_url: str
    accept: str
    not_trained: str
    kept: dict[str, Any]
    max_upload_mb: float | None
    key_page: str | None


@dataclass(frozen=True)
class Draft:
    token: str
    id: str
    expires_at: str


@dataclass(frozen=True)
class Started:
    id: str
    link: str


@dataclass(frozen=True)
class Status:
    phase: str
    note: str
    finished: bool
    # every field of the answer as given (place in line, route, result, refusal…), read by the window by name
    raw: dict[str, Any]


def _text(data: dict[str, Any], name: str, optional: bool = False) -> Any:
    v = data.get(name)
    if v is None and optional:
        return None
    if not isinstance(v, str) or not v:
        raise _unexpected(f"no {name}")
    return v


def _seg(value: str) -> str:
    """One segment of an address the client builds: quoted whole, and never "." or ".." (which the edge resolves away)."""
    if value in ("", ".", ".."):
        raise _unexpected("an empty or dot segment")
    return urllib.parse.quote(value, safe="")


# Where certificates are found when Python's own store is empty, in order: certifi's bundle (KiCad's macOS Python ships it, and
# the plugin's environment sees KiCad's packages), then the system's bundle (macOS and the BSDs; Debian and Ubuntu; Fedora).
SYSTEM_BUNDLES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")


def tls_context() -> ssl.SSLContext:
    """The context the router's certificate is checked with. Python's default store, where it has certificates; else certifi's
    bundle, else the system's. KiCad 10's macOS Python (3.9.13, its OpenSSL looking in a folder of a Python.org install that
    isn't there) loads no certificate at all, so every call failed the check (measured on KiCad 10.0.3). Never unverified."""
    ctx = ssl.create_default_context()
    if ctx.cert_store_stats().get("x509_ca", 0):
        return ctx
    try:
        import certifi

        ctx.load_verify_locations(cafile=certifi.where())
        return ctx
    except (ImportError, OSError, ssl.SSLError):
        pass
    for bundle in SYSTEM_BUNDLES:
        try:
            ctx.load_verify_locations(cafile=bundle)
            return ctx
        except (OSError, ssl.SSLError):
            continue
    return ctx


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 3xx is never followed (urllib's own handler would carry Authorization to the new address, https to http too): it
    comes back as the error it is."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class RouterClient:
    """The router's v1 contract. `on_visitor(token)` is called when the service gives a visitor its token, so the plugin
    keeps it (and so its day's boards count as one visitor's, as a browser's do)."""

    def __init__(self, credentials: Credentials, host: str = ROUTER_HOST, on_visitor: Callable[[str], None] | None = None):
        self.host = check_host(host)
        if credentials.key and not KEY_SHAPE.fullmatch(credentials.key):
            raise RouterError(
                KEY_SHAPE_WRONG,
                "That is not a router key: a key starts with brk_. Copy it again from router.blackstar.inc/key.",
            )
        self.credentials = credentials
        self.on_visitor = on_visitor
        self._opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=tls_context()), _NoRedirect())
        # (never urllib's own "Python-urllib/…", which the edge refuses: every request names the plugin, _headers)
        self._opener.addheaders = []
        # When the step being sent last began or got a piece away (_again).
        self._alive = 0.0

    # --- the calls -------------------------------------------------------------------------------------------------------

    def terms(self) -> Terms:
        """The Terms' words and times the plugin shows before a board leaves the computer."""
        # (asked for as nobody: the Terms are the same for everyone, and nothing of the person's leaves before the notice)
        d = self._json("GET", "/api/v1/terms", anonymous=True)
        kept = d.get("kept")
        mb = d.get("max_upload_mb")
        return Terms(
            version=_text(d, "terms_date"),
            shown=_text(d, "terms_shown"),
            terms_url=_text(d, "terms_url"),
            accept=_text(d, "accept"),
            not_trained=_text(d, "not_trained"),
            kept=kept if isinstance(kept, dict) else {},
            max_upload_mb=mb if isinstance(mb, (int, float)) and not isinstance(mb, bool) else None,
            key_page=_text(d, "key_page", optional=True),
        )

    def new_draft(self, terms: Terms, cancelled: Callable[[], bool] = lambda: False) -> Draft:
        """A draft for one board, under the Terms of that date (the person was shown them: the service refuses an old date as
        terms-changed before any byte of the board is sent)."""
        d = self._again(lambda: self._json("POST", "/api/v1/drafts", {"terms_date": terms.version}), cancelled)
        token = d.get("visitor")
        if token is not None and not (isinstance(token, str) and VISITOR_SHAPE.fullmatch(token)):
            raise _unexpected("a visitor token of another shape")
        if token is not None and not self.credentials.key:
            self.credentials = Credentials(key=None, visitor=token)
            if self.on_visitor:
                self.on_visitor(token)
        return Draft(token=_text(d, "token"), id=_text(d, "id"), expires_at=_text(d, "expires_at"))

    def upload(
        self,
        draft: Draft,
        name: str,
        data: bytes,
        cancelled: Callable[[], bool] = lambda: False,
        on_sent: Callable[[int], None] | None = None,
    ) -> None:
        """Sends one file of the board, in pieces, so Cancel is noticed between them. The service's count of what it took is
        compared with what was sent. A file sent again replaces what came of it before; `on_sent` never falls."""
        path = f"/api/v1/uploads/{_seg(draft.token)}/{_seg(name)}"
        most = 0

        def pieces(deadline):
            nonlocal most
            for i in range(0, len(data), CHUNK):
                if cancelled():
                    raise Cancelled()
                if time.monotonic() > deadline:
                    raise _too_slow()
                yield data[i : i + CHUNK]
                self._alive = time.monotonic()
                if on_sent and i + CHUNK > most:
                    most = i + CHUNK
                    on_sent(min(most, len(data)))

        def put():
            deadline = _deadline(len(data))
            res = self._request("PUT", path, body=pieces(deadline), length=len(data), content_type="application/octet-stream")
            d = self._answer(res, deadline)
            if d.get("bytes") != len(data):
                raise RouterError(CUT_OFF, f"The router took {d.get('bytes')} of the {len(data)} bytes of {name}. Send the board again.")

        self._again(put, cancelled)

    def abandon(self, draft: Draft) -> None:
        self._json("DELETE", f"/api/v1/drafts/{_seg(draft.token)}")

    def start(self, draft: Draft, terms: Terms, options: dict[str, Any] | None = None) -> Started:
        """Starts the uploaded board. The draft's id goes with it, so when the answer is lost (the board may or may not have
        started) the same start is sent again, and the service answers the same board. For the same reason it takes no Cancel."""
        body = {"terms_date": terms.version, "id": draft.id, "options": options or {}}
        path = f"/api/v1/drafts/{_seg(draft.token)}/start"
        d = self._again(lambda: self._json("POST", path, body), codes=(NETWORK, CUT_OFF, TOO_SLOW))
        started = Started(id=_text(d, "id"), link=_text(d, "link"))
        if started.id != draft.id:
            raise _unexpected("another board's id")
        return started

    def status(self, route_id: str) -> Status:
        d = self._json("GET", f"/api/v1/routes/{_seg(route_id)}")
        finished = d.get("finished")
        if not isinstance(finished, bool):
            raise _unexpected("no finished")
        note = d.get("note")
        if not isinstance(note, str):
            raise _unexpected("no note")
        return Status(phase=_text(d, "phase"), note=note, finished=finished, raw=d)

    def stop(self, route_id: str) -> None:
        self._json("POST", f"/api/v1/routes/{_seg(route_id)}/stop")

    def routed_board(self, route_id: str, cancelled: Callable[[], bool] = lambda: False) -> bytes:
        """The routed .kicad_pcb, read in pieces so Cancel is noticed: whole and a KiCad board, never past MAX_BOARD_BYTES, or a
        RouterError. Whole is known by its stated length (Content-Length, or the router's X-Board-Bytes where the edge sends it
        chunked: measured, the router's own download arrives chunked through Caddy and Cloudflare) or by the chunked stream's own end
        (http.client raises when a chunked stream is cut before its last chunk). A body with neither is refused: its end can't be told
        from a cut."""
        res = self._request("GET", f"/api/v1/routes/{_seg(route_id)}/board")
        chunks: list[bytes] = []
        got = 0
        try:
            stated = [v for v in (res.headers.get("Content-Length"), res.headers.get(BOARD_BYTES_HEADER)) if v and v.isdigit()]
            size = int(stated[0]) if stated else None
            chunked = "chunked" in (res.headers.get("Transfer-Encoding") or "").lower()
            if size is None and not chunked:
                raise _unexpected("no length")
            if size is not None and size > MAX_BOARD_BYTES:
                raise RouterError(
                    BOARD_TOO_LARGE,
                    f"The routed board is {size // (1024 * 1024)} MB, more than the plugin takes. "
                    "Download it from the result page instead.",
                )
            deadline = _deadline(size if size is not None else MAX_BOARD_BYTES)
            while size is None or got < size:
                if cancelled():
                    raise Cancelled()
                if time.monotonic() > deadline:
                    raise _too_slow()
                piece = self._read(res, CHUNK if size is None else min(CHUNK, size - got))
                if not piece:
                    break
                chunks.append(piece)
                got += len(piece)
                if got > MAX_BOARD_BYTES:
                    raise RouterError(
                        BOARD_TOO_LARGE,
                        "The routed board is more than the plugin takes. Download it from the result page instead.",
                    )
        finally:
            res.close()
        if size is not None and got != size:
            raise RouterError(CUT_OFF, f"The routed board was cut off after {got} of its {size} bytes. Fetch it again.")
        board = b"".join(chunks)
        # (whole by its framing is not yet a board: a page that ends cleanly is whole too. A KiCad board starts so, and has more to it)
        if board.lstrip()[:10] != b"(kicad_pcb" or len(board) < MIN_BOARD_BYTES or not board.rstrip().endswith(b")"):
            raise _unexpected("not a KiCad board")
        return board

    # --- the transport ---------------------------------------------------------------------------------------------------

    def _again(self, call: Callable[[], Any], cancelled: Callable[[], bool] = lambda: False, codes: tuple = (NETWORK, CUT_OFF)) -> Any:
        """A step of a send, sent again where the router did not answer it: a failure of `codes`, or a page of the edge's own for a
        router that is down. A refusal of the router's own stands, but for the one that passes by itself: an earlier send of the
        file, cut, still arriving. Cancel is noticed while it waits."""
        for _ in range(SEND_AGAIN_TIMES):
            self._alive = time.monotonic()
            try:
                return call()
            except RouterError as e:
                down = e.code == EDGE and e.status >= 500
                if e.code not in (*codes, UPLOAD_ARRIVING) and not (down and (time.monotonic() - self._alive < HELD_S or self._is_up())):
                    if cancelled():
                        raise Cancelled() from None
                    raise
            until = time.monotonic() + SEND_AGAIN_S
            while time.monotonic() < until:
                if cancelled():
                    raise Cancelled()
                time.sleep(0.1)
        return call()

    def _is_up(self) -> bool:
        """Whether the router answers: the edge holds the question while an update restarts it, and answers a 502 where it is down. No key
        goes with it."""
        try:
            self._opener.open(urllib.request.Request(self.host + "/healthz", headers=self._headers(anonymous=True)), timeout=ASK_S).close()
            return True
        except (OSError, http.client.HTTPException):
            return False

    def _headers(self, anonymous: bool = False) -> dict[str, str]:
        h = {"User-Agent": CLIENT_NAME, CLIENT_HEADER: CLIENT_NAME, "Accept": "application/json"}
        if anonymous:
            return h
        if self.credentials.key:
            h["Authorization"] = f"Bearer {self.credentials.key}"
        elif self.credentials.visitor and VISITOR_SHAPE.fullmatch(self.credentials.visitor):
            h[VISITOR_HEADER] = self.credentials.visitor
        return h

    def _request(
        self,
        method: str,
        path: str,
        body=None,
        length: int | None = None,
        content_type: str | None = None,
        anonymous: bool = False,
    ):
        headers = self._headers(anonymous)
        if content_type:
            headers["Content-Type"] = content_type
        if length is not None:
            headers["Content-Length"] = str(length)
        req = urllib.request.Request(self.host + path, data=body, method=method, headers=headers)
        try:
            return self._opener.open(req, timeout=READ_TIMEOUT_S)
        except ValueError:
            # (http.client refuses a header value it can't send, and says the value: never shown, since it may be the key)
            raise RouterError(
                UNSENDABLE,
                "The plugin could not send this request: a value it holds is not one it can send. Paste the key again.",
            ) from None
        except urllib.error.HTTPError as e:
            try:
                raw = e.read(64 * 1024)
            except (OSError, http.client.HTTPException):
                raw = b""
            finally:
                e.close()
            raise _error_from(e.code, raw, e.headers.get("Retry-After") if e.headers else None) from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise self._network(e) from None

    def _network(self, e: BaseException, reading: bool = False) -> RouterError:
        reason = getattr(e, "reason", e)
        if isinstance(reason, ssl.SSLCertVerificationError):
            return RouterError(
                TLS,
                f"The router's certificate could not be checked ({reason}). Check this computer's date and time; if they are "
                "right, KiCad's Python may lack the certificates it needs.",
            )
        if reading and isinstance(reason, (TimeoutError, socket.timeout)):
            return _too_slow()
        return RouterError(
            NETWORK,
            f"The router at {self.host} could not be reached ({reason}). Check this computer's internet connection, then try again.",
        )

    def _read(self, res, n: int) -> bytes:
        """At most n bytes, as soon as any have arrived (read1: a peer that drips can't hold one read past READ_TIMEOUT_S)."""
        try:
            return res.read1(n) if hasattr(res, "read1") else res.read(n)
        except (OSError, http.client.HTTPException) as e:
            raise self._network(e, reading=True) from None

    def _answer(self, res, deadline: float) -> dict[str, Any]:
        """A JSON answer, whole, never past MAX_ANSWER_BYTES or its deadline."""
        chunks: list[bytes] = []
        got = 0
        try:
            length = res.headers.get("Content-Length")
            while True:
                if time.monotonic() > deadline:
                    raise _too_slow()
                piece = self._read(res, CHUNK)
                if not piece:
                    break
                got += len(piece)
                if got > MAX_ANSWER_BYTES:
                    raise _unexpected("too long")
                chunks.append(piece)
        finally:
            res.close()
        if length and length.isdigit() and int(length) != got:
            raise RouterError(CUT_OFF, "The router's answer was cut off. Try again in a moment.")
        try:
            data = json.loads(b"".join(chunks).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise _unexpected("not JSON") from None
        if not isinstance(data, dict):
            raise _unexpected("not an object")
        return data

    def _json(self, method: str, path: str, payload: dict[str, Any] | None = None, anonymous: bool = False) -> dict[str, Any]:
        deadline = time.monotonic() + CALL_DEADLINE_S
        body = json.dumps(payload).encode("utf-8") if payload is not None else (b"" if method in ("POST", "DELETE") else None)
        res = self._request(
            method,
            path,
            body=body,
            length=len(body) if body is not None else None,
            content_type="application/json" if payload is not None else None,
            anonymous=anonymous,
        )
        return self._answer(res, deadline)
