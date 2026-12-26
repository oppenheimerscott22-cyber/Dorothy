"""One explicit public read. No cookies, login, scripting or discovery.

All input, including feed links and headers, is untrusted. The caller receives
inert text and validated citation URLs; no resource referenced by a page is read.
"""
from dataclasses import dataclass
from html.parser import HTMLParser
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
import unicodedata
from urllib.parse import quote, unquote, urlsplit
from urllib.request import getproxies, proxy_bypass
from xml.etree import ElementTree as ET


class SourceError(ValueError):
    """Only fixed local messages may cross the UI boundary."""


MAX_BYTES = 768 * 1024
MAX_ENTRIES = 60
MAX_URL = 512
TIMEOUT = 10.0
# Exact non-editable addresses, also used to label results in the local inbox.
PRESETS = {
    'solidot': ('奇客 Solidot', 'https://www.solidot.org/index.rss'),
    'ithome': ('IT之家', 'https://www.ithome.com/rss/'),
    'nasa': ('NASA 新闻', 'https://www.nasa.gov/feed/'),
    'who': ('世界卫生组织 · 健康饮食', 'https://www.who.int/zh/news-room/fact-sheets/detail/healthy-diet'),
}
_FAKE_IP = ipaddress.ip_network('198.18.0.0/15')
_RESOLVER = threading.BoundedSemaphore(1)
_DENY = (
    'localhost', 'local', 'localdomain', 'internal', 'intranet', 'home', 'lan',
    'corp', 'arpa', 'invalid', 'onion', 'test', 'example', 'alt',
    'qq.com', 'qq.cn', 'qq.com.cn', 'qzone.com', 'douyin.com', 'douyin.cn',
    'douyin.com.cn', 'iesdouyin.com', 'douyinvod.com', 'douyinstatic.com',
)
_ACCOUNT = re.compile(
    r'(^|[/._-])(?:account|user[s]?|member[s]?|profile|private|secret|auth|login|'
    r'password|passwd|api[_-]?key|key|token|cookie|session|signature|invite|'
    r'personal|unsubscribe|oauth|openid|userid|uid|access[_-]?token|'
    r'账号|登录|密码|私信|密钥)(?=$|[/._-]|\d)', re.I
)
_OPAQUE = re.compile(
    r'(?:\d{10,}|[A-Fa-f0-9]{20,}|[A-Za-z0-9_]{32,}|'
    r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})'
)


def public_url(value):
    """Conservative public permalink syntax, without resolving anything."""
    msg = '请使用公开 HTTPS 域名和普通路径，不含账号、参数、片段或私有标识。'
    if (type(value) is not str or not 1 <= len(value) <= MAX_URL
            or any(c.isspace() or not c.isprintable() or c in '\\?#@' for c in value)):
        raise SourceError(msg)
    try:
        u = urlsplit(value)
        host = (u.hostname or '').lower()
        if (u.scheme != 'https' or u.netloc.lower() not in (host, host + ':443')
                or not host.isascii() or len(host) > 253 or '.' not in host
                or not re.fullmatch(r'[a-z]{2,63}', host.rsplit('.', 1)[1])
                or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part)
                       for part in host.split('.'))
                or any(host == end or host.endswith('.' + end) for end in _DENY)):
            raise SourceError(msg)
        path = unquote(u.path or '/', errors='strict')
        if ('//' in path or '/~' in path or re.search(r'/(?:u|me|my|people)/', path, re.I)
                or any(part in ('.', '..') for part in path.split('/'))
                or any(not (c.isalnum() or c in '/-._~') for c in path)
                or unicodedata.normalize('NFKC', path) != path
                or _ACCOUNT.search(host) or _ACCOUNT.search(path) or _OPAQUE.search(host + path)):
            raise SourceError(msg)
        normalized = 'https://' + host + quote(path, safe='/-._~')
        if len(normalized) > MAX_URL:
            raise SourceError(msg)
        return normalized
    except SourceError:
        raise
    except (ValueError, UnicodeError):
        raise SourceError(msg) from None


def _permalink(link, base):
    """Citations are inert; never keep private, tracking or off-site links."""
    if type(link) is str and len(link) <= MAX_URL:
        try:
            if link.startswith('/') and not link.startswith('//'):
                link = 'https://' + urlsplit(base).netloc + link
            safe = public_url(link)
            if urlsplit(safe).netloc == urlsplit(base).netloc:
                return safe
        except SourceError:
            pass
    return base


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SourceError('公开源读取超时，请稍后手动重试。')
    return remaining


def _addresses(host, deadline, *, preset=False):
    # getaddrinfo has no portable timeout. Allow at most one bounded wait.
    # This helper can only complete DNS; a late result cannot initiate HTTP.
    if not _RESOLVER.acquire(blocking=False):
        raise SourceError('上次域名解析尚未结束，请稍后再试。')
    rows = []

    def resolve():
        try:
            rows.extend(socket.getaddrinfo(host + '.', 443, type=socket.SOCK_STREAM))
        except OSError:
            pass
        finally:
            _RESOLVER.release()

    worker = threading.Thread(target=resolve, name='public-reader-dns', daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _RESOLVER.release()
        raise SourceError('暂时无法解析公开域名。') from None
    worker.join(min(4., _remaining(deadline)))
    if worker.is_alive() or not rows:
        raise SourceError('公开域名解析失败或超时。')
    addresses = []
    for family, _, _, _, addr in rows:
        # Reject the entire answer on a mixed set, not just the first address.
        try:
            ip = ipaddress.ip_address(addr[0])
        except ValueError:
            raise SourceError('来源不是公开网络地址。') from None
        # Transparent desktop proxies can map public names to a benchmark
        # address. Permit this transport only for the exact hardcoded reads.
        fake = ip in _FAKE_IP
        if fake and not preset:
            raise SourceError('域名指向代理测试网段，已停止直连。可使用精选来源或手工摘录。')
        if (family not in (socket.AF_INET, socket.AF_INET6)
                or (family == socket.AF_INET) != (ip.version == 4)
                or (not ip.is_global and not fake) or ip.is_reserved or ip.is_multicast
                or ip.is_loopback or ip.is_link_local or ip.is_unspecified
                or (ip.version == 6 and (
                    ip.scope_id is not None or ip.ipv4_mapped is not None or ip.is_site_local
                    or ip.sixtofour is not None or ip.teredo is not None
                    or ip in ipaddress.ip_network('64:ff9b::/96')))):
            raise SourceError('来源不是公开网络地址。')
        pair = (family, str(ip))
        if pair not in addresses:
            addresses.append(pair)
    # Prefer IPv4 when IPv6 is only partially available on the desktop.
    return sorted(addresses, key=lambda row: row[0] != socket.AF_INET)


class _Wire(io.RawIOBase):
    """A read-only HTTPResponse socket shim: bound headers, chunks and slow reads."""
    def __init__(self, tls, deadline):
        super().__init__()
        self.tls = tls
        self.deadline = deadline
        self.left = MAX_BYTES + 65536

    def readable(self):
        return True

    def makefile(self, mode):
        return io.BufferedReader(self)

    def readinto(self, dest):
        if self.left <= 0:
            raise SourceError('公开源响应超过接收上限。')
        self.tls.settimeout(_remaining(self.deadline))
        count = self.tls.recv_into(dest, min(len(dest), self.left))
        self.left -= count
        return count


_MIMES = {
    'application/rss+xml', 'application/atom+xml', 'application/xml', 'text/xml',
    'application/rdf+xml', 'application/feed+json', 'application/json', 'text/html',
    'application/xhtml+xml',
}


def _read(tls, deadline):
    with http.client.HTTPResponse(_Wire(tls, deadline)) as res:
        res.begin()
        if 300 <= res.status < 400:
            raise SourceError('公开源要求跳转，已停止。请核对后直接填写最终公开地址。')
        if res.status != 200:
            raise SourceError('公开源没有返回可读取的文章或订阅。')
        hdr = res.headers
        mime = hdr.get_content_type()
        if (not hdr.get('Content-Type') or mime not in _MIMES
                or any(len(hdr.get_all(h, [])) > 1 for h in (
                    'Content-Type', 'Content-Length', 'Content-Encoding', 'Transfer-Encoding'))
                or hdr.get('Content-Encoding', 'identity').lower() != 'identity'
                or hdr.get('Transfer-Encoding', 'chunked').lower() != 'chunked'
                or ('Transfer-Encoding' in hdr and 'Content-Length' in hdr)):
            raise SourceError('仅接受未压缩的公开 RSS、Atom、JSON Feed 或 HTML 正文。')
        length = hdr.get('Content-Length')
        if length is not None and (not re.fullmatch(r'[0-9]{1,8}', length)
                                   or int(length) > MAX_BYTES):
            raise SourceError('公开源正文超过 768 KiB 或长度异常。')
        data = res.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or (length is not None and len(data) != int(length)):
            raise SourceError('公开源正文超过 768 KiB 或接收不完整。')
        return mime, data


def _local_proxy(host):
    # Never use configuration provided by an inbox request or a page. For a
    # preset only, allow an existing unauthenticated local HTTP CONNECT proxy.
    endpoint = getproxies().get('https')
    if not endpoint or proxy_bypass(host):
        return None
    msg = '精选源只支持已配置的本机 HTTP 代理或直连，不读取代理账户。'
    try:
        p = urlsplit(endpoint)
        if (p.scheme != 'http' or p.hostname not in ('127.0.0.1', 'localhost', '::1')
                or p.username is not None or p.password is not None or p.query or p.fragment
                or p.path not in ('', '/') or not p.port or p.port < 1024):
            raise SourceError(msg)
        if p.hostname == '::1':
            return socket.AF_INET6, '::1', p.port
        return socket.AF_INET, '127.0.0.1', p.port
    except ValueError:
        raise SourceError(msg) from None


def _tunnel(raw, host, deadline):
    raw.settimeout(_remaining(deadline))
    raw.sendall(f'CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n'.encode('ascii'))
    with http.client.HTTPResponse(_Wire(raw, deadline), method='HEAD') as res:
        res.begin()
        if res.status != 200:
            raise SourceError('本机代理未建立精选源的加密连接。')


def _download(url, *, preset=False):
    """The address checked above is exactly the address used to open TLS."""
    deadline = time.monotonic() + TIMEOUT
    u = urlsplit(url)
    if preset and not any(url == pair[1] for pair in PRESETS.values()):
        raise SourceError('请选择内置的公开来源。')
    proxy = _local_proxy(u.hostname) if preset else None
    addresses = [proxy] if proxy else [
        (family, ip, 443) for family, ip in _addresses(u.hostname, deadline, preset=preset)
    ]
    # Explicit client context: certificate and hostname verification are on,
    # and SSLKEYLOGFILE cannot cause export of session keys.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    request = (
        f'GET {u.path} HTTP/1.1\r\nHost: {u.hostname}\r\n'
        'User-Agent: Dorothy-Reader/1.0\r\nAccept-Encoding: identity\r\n'
        'Accept: application/rss+xml, application/atom+xml, application/feed+json, '
        'application/json, application/xml, text/xml, text/html\r\nConnection: close\r\n\r\n'
    ).encode('ascii')
    for family, ip, port in addresses[:3]:
        try:
            raw = socket.socket(family, socket.SOCK_STREAM)
            try:
                raw.settimeout(min(2., _remaining(deadline)))
                raw.connect((ip, port))
            except BaseException:
                raw.close()
                raise
        except OSError:
            continue
        with raw:
            if proxy:
                _tunnel(raw, u.hostname, deadline)
            raw.settimeout(_remaining(deadline))
            with context.wrap_socket(raw, server_hostname=u.hostname) as tls:
                tls.settimeout(_remaining(deadline))
                tls.sendall(request)
                return _read(tls, deadline)
    raise SourceError('未连接到公开源，请检查网络或稍后重试。')


@dataclass(frozen=True, slots=True)
class Entry:
    title: str
    body: str
    url: str


@dataclass(frozen=True, slots=True)
class Batch:
    kind: str
    entries: tuple
    skipped: int = 0


def _flat(s):
    return ' '.join(s.split())


class _Page(HTMLParser):
    # Extract visible text only. No CSS/JS, subrequests, links or page metadata.
    _skip = {'script', 'style', 'noscript', 'template', 'iframe', 'svg', 'math',
             'header', 'nav', 'footer', 'aside', 'form', 'button', 'audio', 'video'}
    _block = {'div', 'section', 'br', 'li', 'p', 'h1', 'h2', 'h3', 'blockquote', 'tr'}
    _void = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta',
             'param', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ignored = []
        self.parts = []
        self.title = []
        self.paragraphs = []
        self.article = []
        self.in_title = self.in_p = False
        self.scope = 0
        self.nodes = 0

    def handle_starttag(self, tag, attrs):
        self.nodes += 1
        if self.nodes > 12000 or len(attrs) > 80:
            raise SourceError('HTML 结构过于复杂。')
        meta = dict(attrs)
        hidden = ('hidden' in meta or 'inert' in meta or (meta.get('aria-hidden') or '').lower() == 'true'
                  or re.search(r'(?:display\s*:\s*none|visibility\s*:\s*hidden)', meta.get('style') or '', re.I))
        if self.ignored or hidden or tag in self._skip:
            if tag not in self._void:
                self.ignored.append(tag)
                if len(self.ignored) > 128:
                    raise SourceError('HTML 结构过于复杂。')
            return
        if tag == 'title':
            self.in_title = True
        elif tag == 'p':
            self.in_p = True
        elif tag in ('article', 'main'):
            self.scope += 1
        if tag in self._block:
            self.handle_data(' ')

    def handle_endtag(self, tag):
        if self.ignored:
            if tag in self.ignored:
                while self.ignored.pop() != tag:
                    pass
            return
        if tag in self._block:
            self.handle_data(' ')
        if tag == 'title':
            self.in_title = False
        elif tag == 'p':
            self.in_p = False
        elif tag in ('article', 'main'):
            self.scope = max(0, self.scope - 1)

    def handle_data(self, s):
        if self.ignored:
            return
        if self.in_title:
            self.title.append(s)
            return
        self.parts.append(s)
        if self.in_p:
            self.paragraphs.append(s)
            if self.scope:
                self.article.append(s)


def _markup(value):
    if value.count('<') > 30000 or value.count('&') > 30000:
        raise SourceError('HTML 结构过于复杂。')
    page = _Page()
    page.feed(value)
    page.close()
    return page


def _fragment(value):
    return _flat(''.join(_markup(value[:24576]).parts))


def _tag(node):
    return node.tag.rsplit('}', 1)[-1].lower()


def _field(node, *names):
    def visible(parent):
        if parent.text:
            yield parent.text
        for sub in parent:
            if _tag(sub) not in _Page._skip and 'hidden' not in sub.attrib:
                yield from visible(sub)
            if sub.tail:
                yield sub.tail

    for name in names:
        for child in node:
            if _tag(child) == name:
                value = ' '.join(visible(child)).strip()
                if value:
                    return value
    return ''


class _BoundedXML(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = self.total = 0

    def doctype(self, name, pubid, system):
        raise SourceError('订阅含文档类型或实体声明，已停止。')

    def start(self, tag, attrs):
        self.total += 1
        self.depth += 1
        if (self.depth > 32 or self.total > 12000 or len(attrs) > 80 or len(tag) > 1024
                or any(len(k) > 1024 or len(v) > 4096 for k, v in attrs.items())):
            raise SourceError('订阅结构过于复杂。')
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _xml(text, url):
    parser = ET.XMLParser(target=_BoundedXML())
    for pos in range(0, len(text), 4096):
        parser.feed(text[pos:pos + 4096])
    root = parser.close()
    if root is None or _tag(root) not in ('rss', 'rdf', 'feed'):
        raise SourceError('未识别到 RSS 或 Atom 订阅。')
    atom = _tag(root) == 'feed'
    container = next((n for n in root if _tag(n) == 'channel'), root) if _tag(root) == 'rss' else root
    nodes = [n for n in container if _tag(n) == ('entry' if atom else 'item')]
    entries = []
    for item in nodes[:MAX_ENTRIES]:
        title = _fragment(_field(item, 'title'))
        desc = _field(item, 'summary', 'description', 'content', 'encoded')
        link = _field(item, 'link')
        if atom:
            link = next((n.get('href') for n in item if _tag(n) == 'link'
                         and n.get('rel', 'alternate') == 'alternate' and n.get('href')), link)
        entries.append(Entry(title, _fragment(desc), _permalink(link, url)))
    return Batch('atom' if atom else 'rss', tuple(entries), max(0, len(nodes) - MAX_ENTRIES))


def _json(text, url):
    if sum(text.count(c) for c in '{}[],:') > 30000:
        raise SourceError('JSON Feed 结构过于复杂。')
    obj = json.loads(text)
    if (type(obj) is not dict or obj.get('version') not in (
            'https://jsonfeed.org/version/1', 'https://jsonfeed.org/version/1.1')
            or type(obj.get('items')) is not list):
        raise SourceError('未识别到 JSON Feed 1 或 1.1 订阅。')

    def field(item, key):
        value = item.get(key)
        return value.strip() if type(value) is str else ''

    entries = []
    for raw in obj['items'][:MAX_ENTRIES]:
        item = raw if type(raw) is dict else {}
        title = field(item, 'title')
        desc = field(item, 'summary') or field(item, 'content_text') or _fragment(field(item, 'content_html'))
        entries.append(Entry(title, desc, _permalink(item.get('url'), url)))
    return Batch('jsonfeed', tuple(entries), max(0, len(obj['items']) - MAX_ENTRIES))


def _parse(mime, data, url):
    if not data or len(data) > MAX_BYTES or b'\0' in data or mime not in _MIMES:
        raise SourceError('正文为空、过大或格式不受支持。')
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise SourceError('公开源仅接受 UTF-8 正文。') from None
    if mime in ('application/json', 'application/feed+json'):
        return _json(text, url)
    if mime in ('text/html', 'application/xhtml+xml'):
        page = _markup(text)
        title = _flat(''.join(page.title))
        body = _flat(''.join(page.article or page.paragraphs))
        if not body:
            raise SourceError('页面没有可提取的静态正文，请手工摘录。')
        return Batch('web', (Entry(title, body, url),))
    return _xml(text, url)


def fetch(value, *, preset=False):
    url = public_url(value)
    try:
        mime, data = _download(url, preset=preset)
        return _parse(mime, data, url)
    except SourceError:
        raise
    except (OSError, http.client.HTTPException):
        raise SourceError('公开源读取失败，请检查网络、证书或稍后手动重试。') from None
    except (ValueError, ET.ParseError, RecursionError, LookupError, AssertionError, OverflowError):
        raise SourceError('公开源格式异常，已停止读取。') from None
