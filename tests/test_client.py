# fixed-dates through 2027-01-01: a Terms date in an error body, read as text
"""Guards: the plugin's client against the router's v1 (client.py), and its settings file (settings.py).

Breaks if: the key or the board can reach an address other than the router's (a redirect followed, an address taken from an
answer, a key sent to a router it wasn't pasted for); a cut-off, over-size or stalled answer is taken as whole or escapes as
something other than a RouterError; the visitor's identity is not kept and sent back as v1 takes it; a settings file that
can't be read is taken for "no settings". Each case runs the client's public calls against a stand-in server on this computer.
"""

from __future__ import annotations

import json
import os
import pickle
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from plugins.blackstar_router import client, settings
from plugins.blackstar_router.client import Credentials, Draft, RouterClient, RouterError

KEY = "brk_" + "k" * 32
VISITOR = "v" * 24
TERMS = "2026-12-01.apps"
SHOWN = "2026-12-01"
TERMS_OBJ = client.Terms(version=TERMS, shown=SHOWN, terms_url="", accept="", not_trained="", kept={}, max_upload_mb=None, key_page=None)
BOARD = b"(kicad_pcb (version 20250114) (generator \"pcbnew\")\n" + b"  (general (thickness 1.6) (legacy_teardrops no))\n" * 8 + b")\n"


class Stand:
    """A stand-in router: each test sets `routes` {(method, path): handler(h) -> None}; every request is kept."""

    def __init__(self):
        self.requests: list[dict] = []
        self.routes: dict = {}
        stand = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _go(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                stand.requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
                # (as the edge in front of the router does: Cloudflare refuses Python's own User-Agent with a page of its own)
                if (self.headers.get("User-Agent") or "").startswith("Python-urllib"):
                    return self.answer(403, b"error code: 1010", {"Server": "cloudflare"})
                fn = stand.routes.get((self.command, self.path))
                if fn is None:
                    self.answer(404, {"version": 1, "error": {"code": "not-found", "message": "No such address."}})
                else:
                    fn(self)

            def answer(self, status: int, data, headers: dict | None = None):
                raw = json.dumps(data).encode() if not isinstance(data, bytes) else data
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                try:
                    self.end_headers()
                    self.wfile.write(raw)
                except ConnectionError:
                    # (a client that hung up before the answer, as the tests of a cut connection do: there is nobody to answer,
                    # and the server's own handling would print a traceback into the test run)
                    pass

            do_GET = do_POST = do_PUT = do_DELETE = _go

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.host = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def ok(data):
    return lambda h: h.answer(200, {"version": 1, **data})


DRAFT = {"token": "t" * 24, "id": "i" * 22, "expires_at": "2026-12-12T10:00:00.000Z", "upload_path": "/somewhere/else"}


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.stand = Stand()
        self.addCleanup(self.stand.close)
        at_once = mock.patch.object(client, "SEND_AGAIN_S", 0)
        at_once.start()
        self.addCleanup(at_once.stop)

    def test_visitor_identity_is_given_kept_and_sent_back_in_its_header(self):
        kept = []
        self.stand.routes[("POST", "/api/v1/drafts")] = ok({**DRAFT, "visitor": VISITOR})
        c = RouterClient(Credentials(), host=self.stand.host, on_visitor=kept.append)
        draft = c.new_draft(TERMS_OBJ)
        self.assertEqual(draft, Draft(token=DRAFT["token"], id=DRAFT["id"], expires_at=DRAFT["expires_at"]))
        self.assertEqual(kept, [VISITOR])
        first = self.stand.requests[0]
        self.assertEqual(json.loads(first["body"]), {"terms_date": TERMS})
        self.assertNotIn("X-Router-Visitor", first["headers"])
        self.assertEqual(first["headers"]["X-Router-Client"], client.CLIENT_NAME)
        self.stand.routes[("POST", "/api/v1/drafts")] = ok(DRAFT)
        c.new_draft(TERMS_OBJ)
        second = self.stand.requests[1]["headers"]
        self.assertEqual(second["X-Router-Visitor"], VISITOR)
        self.assertNotIn("Cookie", second)
        self.assertNotIn("Authorization", second)
        self.assertNotIn(VISITOR, repr(c.credentials))

    def test_a_key_is_sent_as_a_bearer_and_never_with_a_visitor_token(self):
        self.stand.routes[("POST", "/api/v1/drafts")] = ok({**DRAFT, "visitor": VISITOR})
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        c.new_draft(TERMS_OBJ)
        c.new_draft(TERMS_OBJ)
        for r in self.stand.requests:
            self.assertEqual(r["headers"]["Authorization"], f"Bearer {KEY}")
            self.assertNotIn("X-Router-Visitor", r["headers"])

    def test_a_string_that_is_not_a_key_is_refused_before_anything_is_sent(self):
        for wrong in ("bra_" + "x" * 32, KEY + "\n", " " + KEY, KEY + " x"):
            with self.assertRaises(RouterError) as e:
                RouterClient(Credentials(key=wrong), host=self.stand.host)
            self.assertEqual(e.exception.code, client.KEY_SHAPE_WRONG)
            self.assertNotIn(KEY, str(e.exception))
        self.assertEqual(self.stand.requests, [])

    def test_a_header_that_cannot_be_sent_never_shows_its_value(self):
        # (a visitor token is checked by shape before it is sent; a value that slips past any check is refused without being said)
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        c.credentials = Credentials(key=KEY + "\r\nX: y")
        with self.assertRaises(RouterError) as e:
            # (a call that carries the key: the Terms are asked for as nobody)
            c.status("i" * 22)
        self.assertEqual(e.exception.code, client.UNSENDABLE)
        self.assertNotIn(KEY, str(e.exception))
        self.assertNotIn(KEY, repr(e.exception))

    def test_a_redirect_is_never_followed_with_the_key(self):
        elsewhere = Stand()
        self.addCleanup(elsewhere.close)

        def move(h):
            h.send_response(302)
            h.send_header("Location", elsewhere.host + "/api/v1/terms")
            h.send_header("Content-Length", "0")
            h.end_headers()

        self.stand.routes[("GET", "/api/v1/terms")] = move
        with self.assertRaises(RouterError) as e:
            RouterClient(Credentials(key=KEY), host=self.stand.host).terms()
        self.assertEqual(e.exception.code, client.REDIRECT)
        self.assertEqual(elsewhere.requests, [])

    def test_the_upload_goes_to_the_address_the_client_builds_and_its_count_is_checked(self):
        token, name = DRAFT["token"], "my board.kicad_pcb"
        path = f"/api/v1/uploads/{token}/my%20board.kicad_pcb"
        self.stand.routes[("PUT", path)] = ok({"name": name, "bytes": len(BOARD), "files": [name]})
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        draft = Draft(token=token, id=DRAFT["id"], expires_at=DRAFT["expires_at"])
        c.upload(draft, name, BOARD)
        self.assertEqual([r["path"] for r in self.stand.requests], [path])
        self.assertEqual(self.stand.requests[0]["body"], BOARD)
        self.stand.routes[("PUT", path)] = ok({"name": name, "bytes": 3, "files": [name]})
        with self.assertRaises(RouterError) as e:
            c.upload(draft, name, BOARD)
        self.assertEqual(e.exception.code, client.CUT_OFF)

    def test_the_routed_board_whole_or_refused(self):
        path = f"/api/v1/routes/{DRAFT['id']}/board"
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)

        def board(raw: bytes, length: int | None = None):
            def go(h):
                h.send_response(200)
                h.send_header("Content-Type", "application/octet-stream")
                h.send_header("Content-Length", str(len(raw) if length is None else length))
                h.end_headers()
                try:
                    h.wfile.write(raw)
                    h.wfile.flush()
                except OSError:
                    pass  # (the client hung up: Cancel)
                h.close_connection = True

            return go

        self.stand.routes[("GET", path)] = board(BOARD)
        self.assertEqual(c.routed_board(DRAFT["id"]), BOARD)
        # cut off: fewer bytes than stated, then the connection ends
        self.stand.routes[("GET", path)] = board(BOARD[:10], length=len(BOARD))
        with self.assertRaises(RouterError) as e:
            c.routed_board(DRAFT["id"])
        self.assertIn(e.exception.code, (client.CUT_OFF, client.NETWORK))
        # over the cap: refused from its stated length, before it is read
        self.stand.routes[("GET", path)] = board(BOARD)
        with mock.patch.object(client, "MAX_BOARD_BYTES", 8), self.assertRaises(RouterError) as e:
            c.routed_board(DRAFT["id"])
        self.assertEqual(e.exception.code, client.BOARD_TOO_LARGE)
        # Cancel while it arrives
        self.stand.routes[("GET", path)] = board(BOARD * 40000)
        with self.assertRaises(client.Cancelled):
            c.routed_board(DRAFT["id"], cancelled=lambda: True)
        # chunked, as it arrives through the edge: whole by the stream's own end, or by X-Board-Bytes where it is stated
        def chunked(raw: bytes, cut: bool = False, stated: int | None = None):
            def go(h):
                h.protocol_version = "HTTP/1.1"
                h.send_response(200)
                h.send_header("Content-Type", "application/octet-stream")
                h.send_header("Transfer-Encoding", "chunked")
                if stated is not None:
                    h.send_header("X-Board-Bytes", str(stated))
                h.send_header("Connection", "close")
                h.end_headers()
                try:
                    for i in range(0, len(raw), 7):
                        piece = raw[i : i + 7]
                        h.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
                    if not cut:
                        h.wfile.write(b"0\r\n\r\n")
                    h.wfile.flush()
                except OSError:
                    pass
                h.close_connection = True

            return go

        self.stand.routes[("GET", path)] = chunked(BOARD)
        self.assertEqual(c.routed_board(DRAFT["id"]), BOARD)
        self.stand.routes[("GET", path)] = chunked(BOARD, cut=True)
        with self.assertRaises(RouterError) as e:
            c.routed_board(DRAFT["id"])
        self.assertIn(e.exception.code, (client.CUT_OFF, client.NETWORK))
        self.stand.routes[("GET", path)] = chunked(BOARD, stated=len(BOARD) + 5)
        with self.assertRaises(RouterError) as e:
            c.routed_board(DRAFT["id"])
        self.assertEqual(e.exception.code, client.CUT_OFF)
        # neither a length nor chunking: its end can't be told from a cut
        def bare(h):
            h.send_response(200)
            h.send_header("Content-Type", "application/octet-stream")
            h.end_headers()
            h.wfile.write(BOARD)
            h.close_connection = True

        self.stand.routes[("GET", path)] = bare
        with self.assertRaises(RouterError) as e:
            c.routed_board(DRAFT["id"])
        self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)
        # whole by its framing but not a board: too short, or not closed
        for page in (b"(kicad_pcb)", BOARD[:240]):
            self.stand.routes[("GET", path)] = chunked(page)
            with self.assertRaises(RouterError) as e:
                c.routed_board(DRAFT["id"])
            self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)
        # not a KiCad board
        self.stand.routes[("GET", path)] = board(b"<html>a proxy's page</html>")
        with self.assertRaises(RouterError) as e:
            c.routed_board(DRAFT["id"])
        self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)

    def test_an_over_size_or_unreadable_answer_is_a_router_error(self):
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        self.stand.routes[("GET", "/api/v1/routes/x")] = lambda h: h.answer(200, b"[1, 2]")
        with self.assertRaises(RouterError) as e:
            c.status("x")
        self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)
        self.stand.routes[("GET", "/api/v1/routes/x")] = ok({"phase": "routing", "note": "Routing.", "finished": False, "pad": "p" * 64})
        with mock.patch.object(client, "MAX_ANSWER_BYTES", 32), self.assertRaises(RouterError) as e:
            c.status("x")
        self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)
        self.stand.routes[("GET", "/api/v1/routes/x")] = ok({"phase": "routing"})
        with self.assertRaises(RouterError) as e:
            c.status("x")
        self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)

    def test_a_stalled_server_is_a_router_error(self):
        def stall(h):
            h.send_response(200)
            h.send_header("Content-Length", "100")
            h.end_headers()
            h.wfile.write(b'{"version": 1')
            h.wfile.flush()
            time.sleep(2)

        self.stand.routes[("GET", "/api/v1/terms")] = stall
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        with mock.patch.object(client, "READ_TIMEOUT_S", 0.3), self.assertRaises(RouterError) as e:
            c.terms()
        self.assertIn(e.exception.code, (client.TOO_SLOW, client.NETWORK))

    def test_a_start_whose_answer_was_lost_is_sent_again_with_its_id(self):
        path = f"/api/v1/drafts/{DRAFT['token']}/start"
        calls = []

        def start(h):
            calls.append(1)
            if len(calls) == 1:
                h.close_connection = True
                h.connection.close()
                return
            h.answer(200, {"version": 1, "id": DRAFT["id"], "link": "https://router.blackstar.inc/r/x", "status_path": "/x"})

        self.stand.routes[("POST", path)] = start
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        started = c.start(Draft(token=DRAFT["token"], id=DRAFT["id"], expires_at=""), TERMS_OBJ)
        self.assertEqual(started.id, DRAFT["id"])
        self.assertEqual(len(calls), 2)
        for r in self.stand.requests:
            self.assertEqual(json.loads(r["body"]), {"terms_date": TERMS, "id": DRAFT["id"], "options": {}})

    def test_the_terms_version_and_the_day_shown(self):
        answer = {"terms_url": "https://router.blackstar.inc/terms", "terms_date": TERMS, "terms_shown": SHOWN, "accept": "By sending a board you agree to the Terms.",
                  "kept": {"visitor": "24 hours", "account": "7 days"}, "not_trained": "We will not train.", "max_upload_mb": 25, "key_page": "https://router.blackstar.inc/key"}
        self.stand.routes[("GET", "/api/v1/terms")] = ok(answer)
        t = RouterClient(Credentials(), host=self.stand.host).terms()
        self.assertEqual((t.version, t.shown), (TERMS, SHOWN))
        self.stand.routes[("GET", "/api/v1/terms")] = ok({k: v for k, v in answer.items() if k != "terms_shown"})
        with self.assertRaises(RouterError) as e:
            RouterClient(Credentials(), host=self.stand.host).terms()
        self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)

    def test_a_drip_is_too_slow_not_forever(self):
        def drip(h):
            h.send_response(200)
            h.send_header("Content-Length", "100000")
            h.end_headers()
            for _ in range(40):
                try:
                    h.wfile.write(b" ")
                    h.wfile.flush()
                except OSError:
                    return
                time.sleep(0.1)

        self.stand.routes[("GET", "/api/v1/terms")] = drip
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        began = time.monotonic()
        with mock.patch.object(client, "CALL_DEADLINE_S", 0.5), self.assertRaises(RouterError) as e:
            c.terms()
        self.assertEqual(e.exception.code, client.TOO_SLOW)
        self.assertLess(time.monotonic() - began, 2.5)

    def test_a_send_that_meets_the_router_updating_goes_through(self):
        """Guards: each step of a send whose first request the router did not answer (its edge's 502, or the connection dropped), or
        answered with an earlier send still arriving, is sent again, the file whole, and the bar never goes back. Breaks if a board
        sent while the router restarts fails."""
        name = "b.kicad_pcb"
        steps = {
            ("POST", "/api/v1/drafts"): DRAFT,
            ("PUT", f"/api/v1/uploads/{DRAFT['token']}/{name}"): {"name": name, "bytes": len(BOARD), "files": [name]},
            ("POST", f"/api/v1/drafts/{DRAFT['token']}/start"): {"id": DRAFT["id"], "link": "https://router.blackstar.inc/r/x", "status_path": "/x"},
        }

        def drop(h):
            h.close_connection = True
            h.connection.close()

        def arriving(h):
            h.answer(503, {"version": 1, "error": {"code": "upload-arriving", "message": "An earlier send for this board is still arriving."}})

        for unanswered in (lambda h: h.answer(502, b"error code: 502"), drop, arriving):
            self.stand.requests.clear()
            for step, answer in steps.items():
                turns = [unanswered, ok(answer)]
                self.stand.routes[step] = lambda h, turns=turns: turns.pop(0)(h)
            shown = []
            c = RouterClient(Credentials(key=KEY), host=self.stand.host)
            with mock.patch.object(client, "CHUNK", 64):
                draft = c.new_draft(TERMS_OBJ)
                c.upload(draft, name, BOARD, on_sent=shown.append)
            self.assertEqual(c.start(draft, TERMS_OBJ).id, DRAFT["id"])
            self.assertEqual([(r["method"], r["path"]) for r in self.stand.requests], [s for s in steps for _ in range(2)])
            self.assertEqual(self.stand.requests[3]["body"], BOARD)
            self.assertEqual((shown, shown[-1]), (sorted(set(shown)), len(BOARD)))

    def test_a_step_held_for_a_router_that_is_down_is_not_sent_again(self):
        def held(h):
            time.sleep(0.3)
            h.answer(502, b"error code: 502")

        self.stand.routes = {("POST", "/api/v1/drafts"): held, ("GET", "/healthz"): lambda h: h.answer(502, b"error code: 502")}
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        with mock.patch.object(client, "HELD_S", 0.2), self.assertRaises(RouterError) as e:
            c.new_draft(TERMS_OBJ)
        self.assertEqual((e.exception.code, [r["path"] for r in self.stand.requests]), (client.EDGE, ["/api/v1/drafts", "/healthz"]))
        self.assertNotIn("Authorization", self.stand.requests[1]["headers"])
        # (as silent, and the router answers: a file cut near its end on a slow line. It is sent again)
        self.stand.requests.clear()
        turns = [held, ok(DRAFT)]
        self.stand.routes = {("POST", "/api/v1/drafts"): lambda h: turns.pop(0)(h), ("GET", "/healthz"): ok({"ok": True})}
        with mock.patch.object(client, "HELD_S", 0.2):
            self.assertEqual(c.new_draft(TERMS_OBJ).id, DRAFT["id"])
        self.assertEqual([r["path"] for r in self.stand.requests], ["/api/v1/drafts", "/healthz", "/api/v1/drafts"])

    def test_cancel_while_it_waits_to_send_again(self):
        self.stand.routes[("POST", "/api/v1/drafts")] = lambda h: h.answer(502, b"error code: 502")
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        with mock.patch.object(client, "SEND_AGAIN_S", 60), self.assertRaises(client.Cancelled):
            c.new_draft(TERMS_OBJ, cancelled=lambda: len(self.stand.requests) == 1)
        # (and while it asks whether the router is up: the window closes, and never says first that the board was not sent)
        self.stand.requests.clear()
        self.stand.routes[("GET", "/healthz")] = lambda h: h.answer(502, b"error code: 502")
        with mock.patch.object(client, "HELD_S", 0), self.assertRaises(client.Cancelled):
            c.new_draft(TERMS_OBJ, cancelled=lambda: len(self.stand.requests) == 2)

    def test_a_refused_start_is_sent_once_and_an_unknown_one_three_times(self):
        path = f"/api/v1/drafts/{DRAFT['token']}/start"
        draft = Draft(token=DRAFT["token"], id=DRAFT["id"], expires_at="")
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        self.stand.routes[("POST", path)] = lambda h: h.answer(429, {"version": 1, "error": {"code": "day-used", "message": "Used."}})
        with self.assertRaises(RouterError) as e:
            c.start(draft, TERMS_OBJ)
        self.assertEqual((e.exception.code, len(self.stand.requests)), ("day-used", 1))
        # the edge's 502 each time: sent twice more (as the same board), then said
        self.stand.requests.clear()
        self.stand.routes[("POST", path)] = lambda h: h.answer(502, b"error code: 502")
        with self.assertRaises(RouterError) as e:
            c.start(draft, TERMS_OBJ)
        self.assertEqual((e.exception.code, len(self.stand.requests)), (client.EDGE, 3))

    def test_cancel_during_an_upload(self):
        name = "b.kicad_pcb"
        self.stand.routes[("PUT", f"/api/v1/uploads/{DRAFT['token']}/{name}")] = ok({"name": name, "bytes": 0, "files": [name]})
        c = RouterClient(Credentials(key=KEY), host=self.stand.host)
        with self.assertRaises((client.Cancelled, RouterError)):
            c.upload(Draft(token=DRAFT["token"], id=DRAFT["id"], expires_at=""), name, BOARD * 40000, cancelled=lambda: True)

    def test_a_json_page_that_is_not_v1s_is_the_edges(self):
        self.stand.routes[("GET", "/api/v1/terms")] = lambda h: h.answer(400, {"error": {"code": "1020", "message": "Access denied"}})
        with self.assertRaises(RouterError) as e:
            RouterClient(Credentials(key=KEY), host=self.stand.host).terms()
        self.assertEqual(e.exception.code, client.EDGE)

    def test_a_visitor_token_of_another_shape_is_said(self):
        self.stand.routes[("POST", "/api/v1/drafts")] = ok({**DRAFT, "visitor": "short"})
        with self.assertRaises(RouterError) as e:
            RouterClient(Credentials(), host=self.stand.host).new_draft(TERMS_OBJ)
        self.assertEqual(e.exception.code, client.UNEXPECTED_ANSWER)

    def test_a_refusal_keeps_its_code_and_sentence(self):
        err = {"code": "terms-changed", "message": "The Terms changed.", "terms_date": "2027-01-01"}
        self.stand.routes[("POST", "/api/v1/drafts")] = lambda h: h.answer(409, {"version": 1, "error": err})
        with self.assertRaises(RouterError) as e:
            RouterClient(Credentials(), host=self.stand.host).new_draft(TERMS_OBJ)
        self.assertEqual((e.exception.code, str(e.exception), e.exception.extra["terms_date"]), (client.TERMS_CHANGED, "The Terms changed.", "2027-01-01"))
        again = pickle.loads(pickle.dumps(e.exception))
        self.assertEqual((again.code, again.message, again.status), (e.exception.code, e.exception.message, 409))
        self.stand.routes[("POST", "/api/v1/drafts")] = lambda h: h.answer(429, {"version": 1, "error": {"message": "Wait."}})
        with self.assertRaises(RouterError) as e:
            RouterClient(Credentials(), host=self.stand.host).new_draft(TERMS_OBJ)
        self.assertEqual(e.exception.code, client.SLOW_DOWN)


class EveryRequestTest(unittest.TestCase):
    def test_every_call_names_the_plugin_and_the_edge_is_told_apart(self):
        stand = Stand()
        self.addCleanup(stand.close)
        draft = Draft(token=DRAFT["token"], id=DRAFT["id"], expires_at="")
        c = RouterClient(Credentials(key=KEY), host=stand.host)
        calls = [
            c.terms,
            lambda: c.new_draft(TERMS_OBJ),
            lambda: c.upload(draft, "b.kicad_pcb", BOARD),
            lambda: c.start(draft, TERMS_OBJ),
            lambda: c.status("x"),
            lambda: c.stop("x"),
            lambda: c.routed_board("x"),
            lambda: c.abandon(draft),
        ]
        for call in calls:
            with self.assertRaises(RouterError):
                call()
        self.assertEqual({r["headers"].get("User-Agent") for r in stand.requests}, {client.CLIENT_NAME})
        self.assertGreaterEqual(len(stand.requests), len(calls))

        # The edge's own pages: a code of their own, with what the edge printed, never "server" or a parse failure.
        stand.routes[("GET", "/api/v1/terms")] = lambda h: h.answer(403, b"error code: 1010", {"Server": "cloudflare"})
        with self.assertRaises(RouterError) as e:
            c.terms()
        self.assertEqual(e.exception.code, client.EDGE)
        self.assertIn("error code: 1010", str(e.exception))
        # (the edge's JSON page, as the live run met it: its body is not quoted to the person)
        stand.routes[("GET", "/api/v1/terms")] = lambda h: h.answer(502, b'{"type":"https://developers.cloudflare.com/support/error-502/","title":""}')
        with self.assertRaises(RouterError) as e:
            c.terms()
        self.assertEqual(e.exception.code, client.EDGE)
        self.assertNotIn("cloudflare.com", str(e.exception))
        self.assertTrue(client.passing(e.exception))
        stand.routes[("GET", "/api/v1/terms")] = lambda h: h.answer(522, b"<!DOCTYPE html><html>Connection timed out</html>")
        with self.assertRaises(RouterError) as e:
            c.terms()
        self.assertEqual((e.exception.code, e.exception.status), (client.EDGE, 522))
        self.assertIn("not answering", str(e.exception))


class HostTest(unittest.TestCase):
    def test_only_https_or_this_computer(self):
        self.assertEqual(client.check_host("https://router.blackstar.inc/"), "https://router.blackstar.inc")
        self.assertEqual(client.check_host("http://127.0.0.1:4806"), "http://127.0.0.1:4806")
        for bad in ("http://router.blackstar.inc", "ftp://x", "https://x/up", "https://u:p@x", "router.blackstar.inc"):
            with self.assertRaises(ValueError):
                client.check_host(bad)

    def test_the_router_is_fixed_unless_the_environment_names_one(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(settings.router_host(), "https://router.blackstar.inc")
        with mock.patch.dict(os.environ, {settings.HOST_VARIABLE: "http://localhost:4806"}):
            self.assertEqual(settings.router_host(), "http://localhost:4806")
        with mock.patch.dict(os.environ, {settings.HOST_VARIABLE: "http://evil.example"}), self.assertRaises(ValueError):
            settings.router_host()

    def test_a_key_goes_only_to_the_router_it_was_pasted_for(self):
        s = settings.Settings(key=KEY, key_host="https://router.blackstar.inc", visitor=VISITOR, visitor_host="http://localhost:4806")
        self.assertEqual(s.credentials("https://router.blackstar.inc"), Credentials(key=KEY, visitor=None))
        self.assertEqual(s.credentials("http://localhost:4806"), Credentials(key=None, visitor=VISITOR))
        self.assertNotIn(KEY, repr(s))
        self.assertNotIn(VISITOR, repr(s))


class SettingsFileTest(unittest.TestCase):
    def test_absent_is_empty_and_unreadable_is_said(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(settings.load(d), settings.Settings())
            settings.save(os.path.join(d, "inner"), settings.Settings(key=KEY, key_host="https://router.blackstar.inc"))
            self.assertEqual(settings.load(os.path.join(d, "inner")).key, KEY)
            if os.name == "posix":
                self.assertEqual(os.stat(os.path.join(d, "inner", settings.FILE)).st_mode & 0o777, 0o600)
                self.assertEqual(os.stat(os.path.join(d, "inner")).st_mode & 0o777, 0o700)
            for text in ("{not json", "[1]", '{"key": 5}'):
                with open(os.path.join(d, settings.FILE), "w", encoding="utf-8") as f:
                    f.write(text)
                with self.assertRaises(settings.SettingsUnreadable):
                    settings.load(d)
                with self.assertRaises(settings.SettingsUnreadable):
                    settings.save(d, settings.Settings())
            if os.name == "posix" and os.geteuid() != 0:
                inner = os.path.join(d, "inner", settings.FILE)
                os.chmod(inner, 0)
                try:
                    with self.assertRaises(settings.SettingsUnreadable):
                        settings.load(os.path.join(d, "inner"))
                finally:
                    os.chmod(inner, 0o600)



class PassingTest(unittest.TestCase):
    def test_a_failure_that_passes_is_asked_again_a_refusal_never(self):
        for code in (client.NETWORK, client.TOO_SLOW, client.CUT_OFF, client.EDGE, client.SLOW_DOWN, "busy", "server"):
            self.assertTrue(client.passing(RouterError(code, "x")))
        for code in (client.DAY_USED, client.TERMS_CHANGED, client.KEY, "forbidden", "not-found", "gone", "start-failed", client.UNEXPECTED_ANSWER):
            self.assertFalse(client.passing(RouterError(code, "x")))


class NothingBeforeTheNotice(unittest.TestCase):
    """Guards: the Terms are asked for before the notice is shown, so they carry no key and no visitor code; and the plugin never
    waits longer on one answer's "try again in" than MAX_RETRY_AFTER_S. Breaks if the Terms call goes back to the person's
    headers, or a router's (or an edge's) Retry-After of hours holds the window."""

    def test_the_terms_carry_no_key_or_visitor_code(self):
        stand = Stand()
        try:
            # (the stand answers 404: what counts is what the request carried)
            for creds in (Credentials(key=KEY), Credentials(visitor="v" * 22)):
                with self.assertRaises(RouterError):
                    RouterClient(creds, host=stand.host).terms()
            self.assertEqual(len(stand.requests), 2)
            for r in stand.requests:
                self.assertNotIn("Authorization", r["headers"])
                self.assertNotIn(client.VISITOR_HEADER, r["headers"])
        finally:
            stand.close()

    def test_a_retry_after_of_hours_is_capped(self):
        self.assertEqual(client._error_from(503, b"", "86400").retry_after_seconds, client.MAX_RETRY_AFTER_S)
        body = json.dumps({"version": 1, "error": {"code": "busy", "message": "Busy.", "retry_after_seconds": 86400}}).encode()
        self.assertEqual(client._error_from(429, body, None).retry_after_seconds, client.MAX_RETRY_AFTER_S)



class Certificates(unittest.TestCase):
    """Guards: a Python whose own certificate store is empty (KiCad 10's macOS Python, measured on 10.0.3) still checks the
    router's certificate, against certifi's bundle or the system's, and never goes unverified. Breaks if the client goes back to
    ssl.create_default_context() alone, which there fails every call."""

    def test_an_empty_store_takes_a_bundle_and_stays_verified(self):
        import importlib.util
        import ssl

        if importlib.util.find_spec("certifi") is None and not any(os.path.exists(b) for b in client.SYSTEM_BUNDLES):
            self.skipTest("no certifi and no system bundle on this machine (Windows' runner): nothing to load")

        empty = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with mock.patch.object(ssl, "create_default_context", return_value=empty):
            ctx = client.tls_context()
        self.assertGreater(ctx.cert_store_stats()["x509_ca"], 0)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)



class TooLarge(unittest.TestCase):
    """Guards: an upload refused as too large with no words of the router's (measured: the edge's 413 mid-upload) is said as
    that, never as "try again in a moment", which would send the same files to the same refusal."""

    def test_a_bare_413_says_too_large(self):
        e = client._error_from(413, b"", None)
        self.assertEqual(e.code, "too-large")
        self.assertIn("larger than it takes", e.message)
        self.assertNotIn("Try again in a moment", e.message)


if __name__ == "__main__":
    unittest.main()
