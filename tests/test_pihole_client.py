"""base/pihole-sync/pihole_client.py: what is retried, what comes back, and what is labelled.

A fake transport stands in for the network, so the real `requests.Session`
code runs and only the answers are scripted.
"""

import io
import json
import unittest

import logs
import requests
from pihole_client import AdList, ListType, PiholeClient
from requests.adapters import BaseAdapter


class Script(BaseAdapter):
    """Answers each request with the next scripted reply: (status, body), or an exception.

    A body that is a str is sent as it is; anything else is sent as JSON.
    """

    def __init__(self, *replies):
        super().__init__()
        self.replies = list(replies)
        self.sent = []

    def send(self, request, **kwargs):
        self.sent.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        status, body = reply
        response = requests.Response()
        response.status_code = status
        if body is None:
            body = ""
        elif not isinstance(body, str):
            body = json.dumps(body)
        response.raw = io.BytesIO(body.encode())  # read like a socket, so streaming works too
        response.request = request
        return response

    def close(self):
        pass


class Recorder:
    """Stands in for `metrics.Metrics`, keeping each request sample."""

    def __init__(self):
        self.samples = []

    def record_request(self, method, route, status, seconds):
        self.samples.append((method, route, status))


def client(*replies):
    """A client with no delay between retries, three attempts, and a scripted transport."""
    pihole = PiholeClient("http://pihole.invalid", "pw", Recorder(), attempts=3, retry_delay=0)
    script = Script(*replies)
    pihole._http.mount("http://", script)
    return pihole, script


LOGIN = [(401, {"session": {"valid": False}}), (200, {"session": {"valid": True, "sid": "s1"}})]


class Quiet(unittest.TestCase):
    def setUp(self):
        logs.logger.disabled = True

    def tearDown(self):
        logs.logger.disabled = False


class Retries(Quiet):
    def test_a_read_timeout_is_retried(self):
        pihole, script = client(requests.ReadTimeout("slow"), (200, {"groups": [{"id": 1, "name": "Kids"}]}))
        result = pihole.groups()
        self.assertTrue(result.ok)
        self.assertEqual([g.name for g in result.value], ["Kids"])
        self.assertEqual(len(script.sent), 2)

    def test_connection_refused_is_retried_then_fails_with_no_status(self):
        pihole, script = client(*[requests.ConnectionError("refused")] * 3)
        result = pihole.groups()
        self.assertFalse(result.ok)
        self.assertIsNone(result.errors[0].status)
        self.assertEqual(len(script.sent), 3)

    def test_a_retriable_status_is_retried_then_fails_with_that_status(self):
        pihole, script = client((503, {}), (500, {"error": {"key": "busy", "message": "m"}}), (502, {}))
        result = pihole.groups()
        self.assertEqual((result.ok, result.errors[0].status), (False, 502))
        self.assertEqual(len(script.sent), 3)

    def test_a_4xx_is_returned_at_once(self):
        pihole, script = client((409, {"error": {"key": "exists", "message": "already there"}}))
        result = pihole.add_group("Kids")
        self.assertEqual((result.ok, result.errors[0].status), (False, 409))
        self.assertIn("exists: already there", result.errors[0].message)
        self.assertEqual(len(script.sent), 1)

    def test_a_tls_error_is_a_bug_and_not_caught(self):
        # A retry meets the same setup, so it goes to the entry point's catch-all.
        pihole, _ = client(requests.exceptions.SSLError("bad cert"))
        with self.assertRaises(requests.exceptions.SSLError):
            pihole.groups()


class Routes(Quiet):
    def test_the_metric_carries_the_template_and_the_path_is_quoted(self):
        pihole, script = client((204, None))
        self.assertTrue(pihole.delete_list("https://a.example/list.txt", ListType.BLOCK).ok)
        self.assertEqual(
            script.sent[0].url, "http://pihole.invalid/api/lists/https%3A%2F%2Fa.example%2Flist.txt?type=block"
        )
        self.assertEqual(pihole._metrics.samples, [("DELETE", "/api/lists/{address}", "204")])

    def test_every_attempt_is_a_sample(self):
        pihole, _ = client(requests.ReadTimeout("slow"), (200, {"clients": []}))
        pihole.clients()
        self.assertEqual(pihole._metrics.samples, [("GET", "/api/clients", "error"), ("GET", "/api/clients", "200")])

    def test_update_writes_the_object_back(self):
        pihole, script = client((200, {}))
        pihole.update_list(AdList("https://a.example/l", ListType.ALLOW, groups=(0, 2), comment="c"))
        self.assertEqual(
            json.loads(script.sent[0].body),
            {"address": "https://a.example/l", "enabled": True, "comment": "c", "groups": [0, 2]},
        )


class Shape(Quiet):
    def test_a_missing_list_says_what_was_expected_and_what_was_found(self):
        pihole, _ = client((200, {"something_else": []}))
        result = pihole.groups()
        self.assertFalse(result.ok)
        self.assertIn("expected a list under 'groups', found: {\"something_else\": []}", result.errors[0].message)

    def test_a_missing_field_names_the_field_and_shows_the_item(self):
        pihole, _ = client((200, {"groups": [{"name": "Kids"}]}))
        message = pihole.groups().errors[0].message
        self.assertIn("expected field 'id' in an item of 'groups'", message)
        self.assertIn('{"name": "Kids"}', message)

    def test_an_answer_that_is_not_json_keeps_the_text_to_show(self):
        pihole, _ = client((200, "<html>proxy error</html>"))
        self.assertIn("<html>proxy error</html>", pihole.groups().errors[0].message)


class Session(Quiet):
    def test_a_refused_password_is_a_401_and_not_retried(self):
        pihole, script = client((401, {"session": {"valid": False}}), (401, {"session": {"valid": False}}))
        result = pihole.login()
        self.assertEqual((result.ok, result.errors[0].status), (False, 401))
        self.assertEqual(len(script.sent), 2)  # the GET that found a password is needed, and one POST

    def test_no_password_means_no_session_and_no_logout(self):
        pihole, script = client((200, {"session": {"valid": True, "sid": None}}))
        with pihole:
            self.assertTrue(pihole.login().ok)
        self.assertEqual([r.method for r in script.sent], ["GET"])

    def test_the_session_id_is_sent_and_logged_out_even_when_the_block_raises(self):
        pihole, script = client(*LOGIN, (204, None))
        with self.assertRaises(RuntimeError), pihole:
            pihole.login()
            raise RuntimeError("boom")
        logout = script.sent[-1]
        self.assertEqual((logout.method, logout.headers["X-FTL-SID"]), ("DELETE", "s1"))

    def test_a_failed_logout_warns_once_and_does_not_raise(self):
        pihole, script = client(*LOGIN, requests.ConnectionError("gone"))
        logs.logger.disabled = False
        with self.assertLogs("pihole-sync", "WARNING") as captured, pihole:
            pihole.login()
        self.assertIn("LOGOUT FAILED", "\n".join(captured.output))
        self.assertEqual(len(script.sent), 3)  # logout is tried once


class Gravity(Quiet):
    def test_a_rebuild_cut_off_part_way_is_a_failure(self):
        pihole, _ = client(requests.exceptions.ChunkedEncodingError("cut"))
        result = pihole.run_gravity()
        self.assertFalse(result.ok)
        self.assertIsNone(result.errors[0].status)

    def test_a_finished_rebuild_is_ok(self):
        pihole, _ = client((200, "  [i] Done.\n"))
        self.assertTrue(pihole.run_gravity().ok)
