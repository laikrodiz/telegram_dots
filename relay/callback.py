"""Outbound transport for one synthetic MCP wake event. No server or Telegram access."""
import base64
import datetime
import hashlib
import hmac
import http.client
import ipaddress
import json
import re
import secrets
import socket
import ssl
import time
from urllib.parse import urlsplit


def destination(url, allowed_hosts):
    if len(url) > 2048 or any(ord(c) < 33 or ord(c) > 126 for c in url):
        raise ValueError("invalid callback URL")
    u = urlsplit(url)
    if (u.scheme != "https" or u.port not in (443, None) or u.username is not None
            or u.password is not None or u.fragment or not u.hostname
            or u.hostname not in allowed_hosts or not u.path.startswith("/")
            or not re.fullmatch(r"[a-z0-9.-]+", u.hostname)):
        raise ValueError("callback host or scheme not authorized")
    return u.hostname, u.path + ("?" + u.query if u.query else "")


def public_addresses(host, resolver=socket.getaddrinfo):
    answers = resolver(host, 443, 0, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    validated = []
    for family, _, _, _, sockaddr in answers:
        ip = ipaddress.ip_address(sockaddr[0])
        if (family not in (socket.AF_INET, socket.AF_INET6)
                or not ip.is_global or ip.is_multicast or ip.is_reserved
                or str(ip) == "192.0.0.9" or str(ip) == "192.0.0.10"
                or isinstance(ip, ipaddress.IPv6Address) and (
                    ip.ipv4_mapped is not None or ip.sixtofour is not None
                    or ip.teredo is not None or ip in ipaddress.ip_network("64:ff9b::/96")
                    or ip in ipaddress.ip_network("64:ff9b:1::/48"))):
            raise ValueError("nonpublic or translated callback address")
        validated.append((family, sockaddr))
    if not validated:
        raise ValueError("callback has no public addresses")
    return validated


class PinnedConnection(http.client.HTTPSConnection):
    def __init__(self, host, pinned):
        super().__init__(host, 443, timeout=5, context=ssl.create_default_context())
        self.pinned = pinned

    def connect(self):
        for family, address in self.pinned:
            sock = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)
            try:
                sock.settimeout(self.timeout)
                sock.connect(address)
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except OSError:
                sock.close()
        raise ConnectionError("trusted callback TLS connection failed")


def encode(secret, subscription_id, message_id, data, now=None):
    if not secret.startswith("whsec_"):
        raise ValueError("invalid signing secret")
    key = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
    if not 24 <= len(key) <= 64:
        raise ValueError("invalid signing key length")
    if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", x)
               for x in (subscription_id, message_id)):
        raise ValueError("invalid webhook identifier")
    timestamp = str(int(time.time()) if now is None else now)
    body = json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode()
    material = f"{message_id}.{timestamp}.".encode() + body
    digest = hmac.new(key, material, hashlib.sha256).digest()
    return body, {"Content-Type": "application/json", "webhook-id": message_id,
                  "webhook-timestamp": timestamp,
                  "webhook-signature": "v1," + base64.b64encode(digest).decode(),
                  "X-MCP-Subscription-Id": subscription_id}


class CallbackHttpError(ConnectionError):
    def __init__(self,status):
        self.status=status
        super().__init__('callback HTTP rejection')

def post(url, allowed_hosts, secret, subscription_id, message_id, data,
         *, resolver=socket.getaddrinfo, connection=PinnedConnection):
    host, path = destination(url, allowed_hosts)
    pinned = public_addresses(host, resolver)
    body, headers = encode(secret, subscription_id, message_id, data)
    conn = connection(host, pinned)
    try:
        conn.request("POST", path, body=body, headers=headers)
        response = conn.getresponse()
        if not (200 <= response.status < 300):
            raise CallbackHttpError(response.status)
        raw = response.read(4097)
        if len(raw) > 4096:
            raise ConnectionError("callback response exceeded limit")
        return raw
    finally:
        conn.close()


def verify(url, allowed_hosts, secret, subscription_id, *, transport=post):
    challenge = secrets.token_urlsafe(24)
    raw = transport(url, allowed_hosts, secret, subscription_id,
                    "msg_verification_" + secrets.token_hex(16),
                    {"type": "verification", "challenge": challenge})
    result = json.loads(raw)
    actual = result.get("challenge") if isinstance(result, dict) else None
    if not isinstance(actual, str) or not hmac.compare_digest(actual.encode(), challenge.encode()):
        raise ConnectionError("callback did not echo the verification challenge")

