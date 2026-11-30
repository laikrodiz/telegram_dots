"""Owner-only Telegram attachment selection and bounded download (stdlib only)."""
from dataclasses import dataclass
import http.client
import re

HOST = "api.telegram.org"
LIMITS = {"voice": 2 << 20, "image": 4 << 20, "pdf": 8 << 20}
ALLOWED = {
    "voice": {"audio/ogg", "audio/opus", "application/ogg"},
    "image": {"image/jpeg", "image/png"},
    "pdf": {"application/pdf"},
}
DIRS = {"voice": {"voice", "audio"}, "image": {"photos", "documents"}, "pdf": {"documents"}}
EXT = {"voice": {"oga", "ogg", "opus"}, "image": {"jpg", "jpeg", "png"}, "pdf": {"pdf"}}
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,512}", re.ASCII)
BASENAME = re.compile(r"[A-Za-z0-9_-]{1,160}\.[A-Za-z0-9]{1,6}", re.ASCII)
TOKEN = re.compile(r"[0-9]{1,24}:[A-Za-z0-9_-]{16,128}", re.ASCII)


class MediaError(Exception):
    """Fixed diagnostic only; never allow a remote URL, path, or token into it."""


@dataclass(frozen=True)
class Media:
    kind: str
    file_id: str
    size: int | None
    mime: str | None


@dataclass(frozen=True)
class Download:
    kind: str
    mime: str
    data: bytes


def _dict(x):
    return x if isinstance(x,dict) else {}


def _mime(value):
    return value.split(";",1)[0].strip().lower() if isinstance(value,str) else None


def _size(x, limit):
    if x is None:
        return None
    if type(x) is not int or not 1 <= x <= limit:
        raise MediaError("attachment size unsupported")
    return x


def _one(kind, m, *, optional_mime=False):
    f = m.get("file_id")
    mime = _mime(m.get("mime_type"))
    if not isinstance(f,str) or not FILE_ID.fullmatch(f):
        raise MediaError("attachment descriptor unsupported")
    if mime not in ALLOWED[kind] and not (optional_mime and m.get("mime_type") is None):
        raise MediaError("attachment type unsupported")
    return Media(kind, f, _size(m.get("file_size"), LIMITS[kind]), mime)


def select(update, owner):
    """Return one attachment, or None, only for the paired private user and chat."""
    m = _dict(_dict(update).get("message"))
    owner = _dict(owner)
    chat, sender = _dict(m.get("chat")), _dict(m.get("from"))
    uid, cid = owner.get("user_id"), owner.get("chat_id")
    if (type(uid) is not int or type(cid) is not int or uid <= 0 or uid != cid
        or type(chat.get("id")) is not int or type(sender.get("id")) is not int
        or chat.get("type") != "private" or chat.get("id") != cid
        or sender.get("id") != uid or sender.get("is_bot") is not False):
        return None
    if m.get("voice") is not None:
        v = _dict(m["voice"])
        duration = v.get("duration")
        if type(duration) is not int or not 0 <= duration <= 600:
            raise MediaError("voice duration unsupported")
        return _one("voice", v, optional_mime=True)
    if m.get("photo") is not None:
        if not isinstance(m["photo"], list) or not 1 <= len(m["photo"]) <= 20:
            raise MediaError("photo descriptor unsupported")
        ranked = []
        for v in m["photo"]:
            v = _dict(v)
            w, h = v.get("width"), v.get("height")
            if type(w) is not int or type(h) is not int or not 1 <= w <= 8192 or not 1 <= h <= 8192 or w*h > 20_000_000:
                continue
            try:
                ranked.append((w*h, _one("image", v, optional_mime=True)))
            except MediaError:
                continue
        if not ranked:
            raise MediaError("photo size or type unsupported")
        return max(ranked, key=lambda x:x[0])[1]
    if m.get("document") is not None:
        d = _dict(m["document"])
        mime = _mime(d.get("mime_type"))
        if mime in ALLOWED["pdf"]: return _one("pdf",d)
        if mime in ALLOWED["image"]: return _one("image",d)
        raise MediaError("document type unsupported")
    return None


def _path(kind, value):
    if not isinstance(value,str) or len(value) > 194:
        raise MediaError("attachment path rejected")
    parts=value.split("/")
    if len(parts)!=2 or parts[0] not in DIRS[kind] or not BASENAME.fullmatch(parts[1]) or parts[1].rsplit(".",1)[1].lower() not in EXT[kind]:
        raise MediaError("attachment path rejected")
    return value


def _safe_pixels(width,height):
    return 1<=width<=8192 and 1<=height<=8192 and width*height<=20_000_000


def _jpeg_size(data):
    # A bounded marker walk, stopping before compressed scan data.
    sof={0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF}
    pos=2
    for _ in range(512):
        if pos+4>len(data) or data[pos]!=0xFF: return False
        while pos<len(data) and data[pos]==0xFF: pos+=1
        if pos+3>len(data): return False
        marker=data[pos];pos+=1
        if marker in (0x00,0xD9,0xDA): return False
        size=int.from_bytes(data[pos:pos+2],"big")
        if size<2 or pos+size>len(data): return False
        if marker in sof:
            if size<8: return False
            h=int.from_bytes(data[pos+3:pos+5],"big")
            w=int.from_bytes(data[pos+5:pos+7],"big")
            return _safe_pixels(w,h)
        pos+=size
    return False


def _sniff(kind, data):
    if kind == "image" and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9") and _jpeg_size(data):
        return "image/jpeg"
    if kind == "image" and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR") and data.endswith(b"IEND\xaeB\x60\x82") and len(data)>=45 and _safe_pixels(int.from_bytes(data[16:20],"big"),int.from_bytes(data[20:24],"big")):
        return "image/png"
    if kind == "pdf" and re.match(br"%PDF-(?:1\.[0-9]|2\.0)[\r\n]",data) and b"%%EOF" in data[-1024:]:
        return "application/pdf"
    # First Ogg page must contain the Opus ID header. Do not accept generic Ogg/Vorbis.
    if kind == "voice" and len(data) >= 47 and data[:6] == b"OggS\x00\x02":
        count=data[26]
        start=27+count
        if count and len(data) >= start+19 and data[27]>=19 and data[start:start+9]==b"OpusHead\x01":
            return "audio/ogg"
    raise MediaError("attachment signature rejected")


def download(bot, media, *, connection=http.client.HTTPSConnection, timeout=12):
    """Use existing Bot protocol (bot.token + bot.call). Return memory-only Download."""
    conn=None
    try:
        if not isinstance(media,Media) or media.kind not in LIMITS or not isinstance(media.file_id,str) or not FILE_ID.fullmatch(media.file_id):
            raise MediaError("attachment descriptor unsupported")
        kind, limit = media.kind, LIMITS[media.kind]
        _size(media.size,limit)
        token = bot.token
        if not isinstance(token,str) or not TOKEN.fullmatch(token):
            raise MediaError("attachment transport unavailable")
        info=bot.call("getFile", {"file_id": media.file_id}, timeout=timeout)
        if not isinstance(info,dict) or info.get("file_id") != media.file_id:
            raise MediaError("attachment identity mismatch")
        expected=_size(info.get("file_size"), limit)
        if expected is not None and media.size is not None and expected!=media.size:
            raise MediaError("attachment size mismatch")
        expected=expected or media.size
        path=_path(kind,info.get("file_path"))
        conn=connection(HOST,443,timeout=timeout)
        conn.request("GET","/file/bot"+token+"/"+path,headers={"Accept-Encoding":"identity"})
        response=conn.getresponse()
        # http.client does not follow redirects, so do not read Location at all.
        if response.status != 200:
            raise MediaError("attachment fetch rejected")
        if (_mime(response.getheader("Content-Encoding")) not in (None,"identity")):
            raise MediaError("attachment encoding rejected")
        ct=_mime(response.getheader("Content-Type"))
        if ct is not None and ct != "application/octet-stream" and ct not in ALLOWED[kind]:
            raise MediaError("attachment response type rejected")
        length=response.getheader("Content-Length")
        if length is not None:
            if not isinstance(length,str) or not re.fullmatch(r"[0-9]{1,9}",length):
                raise MediaError("attachment size mismatch")
            declared=_size(int(length),limit)
            if expected is not None and expected != declared:
                raise MediaError("attachment size mismatch")
            expected=declared
        data=response.read(limit+1)
        if not isinstance(data,bytes) or not 1<=len(data)<=limit or (expected is not None and expected!=len(data)):
            raise MediaError("attachment size mismatch")
        mime=_sniff(kind,data)
        if kind != "voice" and ((ct not in (None,"application/octet-stream",mime)) or media.mime not in (None,mime)):
            raise MediaError("attachment response type mismatch")
        return Download(kind,mime,data)
    except MediaError:
        raise
    except Exception:
        raise MediaError("attachment transport unavailable") from None
    finally:
        if conn is not None:
            try: conn.close()
            except Exception: pass
