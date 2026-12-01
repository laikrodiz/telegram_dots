"""Owner-only Telegram attachment selection and bounded download (stdlib only)."""
from dataclasses import dataclass
import http.client
import re
import subprocess
from process_media import executable

HOST = "api.telegram.org"
LIMITS = {"voice": 2 << 20, "image": 4 << 20, "pdf": 8 << 20, "sticker": 512 << 10}
ALLOWED = {
    "voice": {"audio/ogg", "audio/opus", "application/ogg"},
    "image": {"image/jpeg", "image/png"},
    "pdf": {"application/pdf"},
    "sticker": {"image/webp", "image/png", "image/jpeg"},
}
DIRS = {"voice": {"voice", "audio"}, "image": {"photos", "documents"}, "pdf": {"documents"}, "sticker": {"stickers", "thumbnails", "thumbs", "photos"}}
EXT = {"voice": {"oga", "ogg", "opus"}, "image": {"jpg", "jpeg", "png"}, "pdf": {"pdf"}, "sticker": {"webp", "png", "jpg", "jpeg"}}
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


def sticker_hint(value):
    v=_dict(value)
    e=v.get('emoji')
    # Only emoji-like code points and selectors; never copy pack names or arbitrary text.
    if not (isinstance(e,str) and 1<=len(e)<=16 and
            re.fullmatch(r'[‍⃣☀-⟿️🀀-🫿0-9#*]+',e) and
            any(ord(c)>=0x2600 and ord(c)!=0xfe0f for c in e)):
        e=None
    kind='video' if v.get('is_video') is True else 'animated' if v.get('is_animated') is True else 'static'
    return '[Telegram '+kind+' sticker'+(' '+e if e else '')+']'


def _sticker_pixel_size(data):
    if data.startswith(b'RIFF') and data[8:12]==b'WEBP' and len(data)>=30 and int.from_bytes(data[4:8],'little')+8==len(data):
        if data[12:16]==b'VP8X' and not (data[20]&2):
            return 1+int.from_bytes(data[24:27],'little'),1+int.from_bytes(data[27:30],'little')
        if data[12:16]==b'VP8 ' and data[23:26]==b'\x9d\x01\x2a':
            return int.from_bytes(data[26:28],'little')&16383,int.from_bytes(data[28:30],'little')&16383
        if data[12:16]==b'VP8L' and data[20]==47:
            bits=int.from_bytes(data[21:25],'little')
            return 1+(bits&16383),1+((bits>>14)&16383)
    return 0,0


def sticker_png(media):
    if media.mime=='image/png': return media.data
    fmt='webp_pipe' if media.mime=='image/webp' else 'mjpeg'
    ffmpeg=executable('ffmpeg')
    if not ffmpeg:raise MediaError('sticker preview unavailable')
    try:
        # Fixed format, stdin/stdout only, no URLs, one small RGBA frame.
        proc=subprocess.run([ffmpeg,'-nostdin','-v','error','-protocol_whitelist','pipe',
             '-max_alloc','16777216','-threads','1','-f',fmt,'-i','pipe:0','-frames:v','1',
             '-map_metadata','-1','-threads','1','-pix_fmt','rgba','-c:v','png','-f','image2pipe','pipe:1'],
             input=media.data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=4,check=True)
        b=proc.stdout
        if len(b)>2<<20 or _sniff('image',b)!='image/png' or max(int.from_bytes(b[16:20],'big'),int.from_bytes(b[20:24],'big'))>512:
            raise MediaError('sticker preview rejected')
        return b
    except (OSError,subprocess.SubprocessError,MediaError):
        raise MediaError('sticker preview unavailable') from None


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
    if m.get("sticker") is not None:
        v=_dict(m["sticker"])
        if v.get("is_animated") is True or v.get("is_video") is True:
            # One Telegram-provided preview, never decode TGS/WebM here.
            v=_dict(v.get("thumbnail"))
            if not v: return None
        w,h=v.get("width"),v.get("height")
        if type(w) is not int or type(h) is not int or not 1<=w<=512 or not 1<=h<=512:
            raise MediaError("sticker dimensions unsupported")
        return _one("sticker",v,optional_mime=True)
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


def _jpeg_size(data,max_dim=8192):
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
            return _safe_pixels(w,h) and max(w,h)<=max_dim
        pos+=size
    return False


def _sniff(kind, data):
    if kind=='sticker':
        w,h=_sticker_pixel_size(data)
        if 1<=w<=512 and 1<=h<=512:
            return 'image/webp'
        if data.startswith(b'\x89PNG') and _sniff('image',data)=='image/png' and max(int.from_bytes(data[16:20],'big'),int.from_bytes(data[20:24],'big'))<=512:
            return 'image/png'
        if data.startswith(b'\xff\xd8') and data.endswith(b'\xff\xd9') and _jpeg_size(data,max_dim=512):
            return 'image/jpeg'
        raise MediaError('sticker signature rejected')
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
