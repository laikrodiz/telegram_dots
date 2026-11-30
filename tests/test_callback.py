import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'relay'))
import base64
import hmac
import json
import socket
import unittest
from callback import destination, encode, public_addresses, post, verify

KEY = b"x" * 32
SECRET = "whsec_" + base64.b64encode(KEY).decode()
HOST = "callback.example.com"
URL = "https://" + HOST + "/mcp-events/test"
SUB = "sub_synthetic"

def resolver(*ips):
    return lambda *_: [(socket.AF_INET6 if ":" in ip else socket.AF_INET, 1, 6, "",
                        (ip, 443, 0, 0) if ":" in ip else (ip, 443)) for ip in ips]

class CallbackTest(unittest.TestCase):
    def test_signature_matches_exact_body(self):
        body, h = encode(SECRET, SUB, "evt_1", {"probe": "dummy"}, now=123)
        expected = base64.b64encode(hmac.digest(KEY, b"evt_1.123." + body, "sha256")).decode()
        self.assertEqual(h["webhook-signature"], "v1," + expected)
        self.assertEqual(h["X-MCP-Subscription-Id"], SUB)

    def test_destination_validation(self):
        self.assertEqual(destination(URL, {HOST}), (HOST, "/mcp-events/test"))
        for bad in (URL.replace("https", "http"), URL.replace(HOST, HOST + ".bad"),
                    URL.replace(HOST, "user@" + HOST), URL.replace(HOST, HOST + ":444"),
                    URL + "#bad", URL + "\n"):
            with self.assertRaises(ValueError):
                destination(bad, {HOST})

    def test_mixed_answers_and_translated_addresses_are_rejected(self):
        for bad in ("127.0.0.1", "169.254.169.254", "10.1.2.3", "::1",
                    "::ffff:8.8.8.8", "64:ff9b::808:808", "224.1.1.1", "2002:808:808::"):
            with self.assertRaises(ValueError):
                public_addresses(HOST, resolver("8.8.8.8", bad))

    def test_verification_echo(self):
        verify(URL, {HOST}, SECRET, SUB,
               transport=lambda *args: json.dumps({"challenge": args[-1]["challenge"]}).encode())
        with self.assertRaises(ConnectionError):
            verify(URL, {HOST}, SECRET, SUB, transport=lambda *_: b'{"challenge":"wrong"}')

    def test_delivery_verifies_pinned_destination_and_rejects_redirect(self):
        payload = {"eventId":"evt_fixture","name":"dots.telegram.message","data":{"message_key":"jt_"+"0"*32}}
        outer = self
        class MockConnection:
            status = 200
            def __init__(self, host, pinned):
                outer.assertEqual(host, HOST)
                outer.assertEqual(pinned[0][1], ("8.8.8.8", 443))
            def request(self, method, path, body, headers):
                outer.assertEqual(method, "POST")
                outer.assertEqual(path, "/mcp-events/test")
                outer.assertEqual(json.loads(body), payload)
                outer.assertEqual(headers["webhook-id"], payload["eventId"])
            def getresponse(self): return self
            def read(self, n): return b'{}'
            def close(self): pass
        self.assertEqual(post(URL, {HOST}, SECRET, SUB, payload["eventId"], payload,
                              resolver=resolver("8.8.8.8"), connection=MockConnection), b'{}')
        MockConnection.status = 302
        with self.assertRaises(ConnectionError):
            post(URL, {HOST}, SECRET, SUB, payload["eventId"], payload,
                 resolver=resolver("8.8.8.8"), connection=MockConnection)

if __name__ == "__main__":
    unittest.main()
