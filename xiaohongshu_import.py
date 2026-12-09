"""Extract text for the local Xiaohongshu article composer."""

import base64
from html.parser import HTMLParser
from io import BytesIO
import re
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


MAX_DOCX_BYTES = 5 * 1024 * 1024
MAX_MARKUP_BYTES = 4 * 1024 * 1024
WORD_NS = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def wechat_url(value):
    try:
        url = urlsplit(value)
    except (ValueError, TypeError) as error:
        raise ValueError('请输入有效的微信公众号文章链接。') from error
    if (url.scheme != 'https' or url.netloc.lower() != 'mp.weixin.qq.com'
            or len(value) > 2000 or any(char.isspace() for char in value)
            or not re.fullmatch(r'/s(?:/[A-Za-z0-9_-]+)?/?', url.path)):
        raise ValueError('请输入 https://mp.weixin.qq.com/s 开头的公开文章链接。')
    return urlunsplit(('https', 'mp.weixin.qq.com', url.path, url.query, ''))


class ArticleHTML(HTMLParser):
    blocks = {'article', 'br', 'div', 'h1', 'h2', 'h3', 'li', 'p', 'section'}
    void = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__()
        self.title = ''
        self.parts = []
        self.stack = []
        self.seen_body = False
        self.skipping = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta' and attrs.get('property') == 'og:title':
            self.title = attrs.get('content') or ''
        if not self.stack:
            if not self.seen_body and attrs.get('id') == 'js_content' and tag not in self.void:
                self.stack.append(tag)
                self.seen_body = True
            return
        if tag in ('script', 'style'):
            self.skipping = True
        if not self.skipping and tag in self.blocks:
            self.parts.append('\n')
        if tag not in self.void:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            index = len(self.stack) - 1 - self.stack[::-1].index(tag)
            del self.stack[index:]
            if tag in self.blocks:
                self.parts.append('\n')
        if tag in ('script', 'style'):
            self.skipping = False

    def handle_data(self, data):
        if self.stack and not self.skipping:
            self.parts.append(re.sub(r'\s+', ' ', data))


class WechatRedirect(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.hostname == 'mp.weixin.qq.com' and target.path == '/mp/wappoc_appmsgcaptcha':
            raise ValueError('微信要求验证后才能阅读这篇文章。可打开原文，再粘贴正文。')
        try:
            allowed_url = wechat_url(newurl)
        except ValueError as error:
            raise ValueError('公众号文章跳转到了不可直接读取的页面。可打开原文，再粘贴正文。') from error
        return super().redirect_request(req, fp, code, msg, headers, allowed_url)


def read_wechat(value):
    url = wechat_url(value)
    opener = build_opener(ProxyHandler({}), WechatRedirect())
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'text/html'})
    try:
        with opener.open(request, timeout=5) as response:
            if response.headers.get_content_type() != 'text/html':
                raise ValueError('公众号链接没有返回可读的文章页面。')
            raw = response.read(MAX_MARKUP_BYTES + 1)
    except (URLError, OSError) as error:
        raise ValueError('暂时无法读取公众号文章。可复制正文到编辑器。') from error
    if len(raw) > MAX_MARKUP_BYTES:
        raise ValueError('公众号页面超出读取上限。可复制正文到编辑器。')
    parser = ArticleHTML()
    parser.feed(raw.decode('utf-8', errors='replace'))
    parser.close()
    text = '\n'.join(line.strip() for line in ''.join(parser.parts).splitlines() if line.strip())
    if not text:
        raise ValueError('没有读到公开文章正文。可复制正文到编辑器。')
    return {'title': parser.title.strip(), 'text': text, 'source_url': url}


def read_docx(encoded):
    if len(encoded) > ((MAX_DOCX_BYTES + 2) // 3) * 4:
        raise ValueError('Word 文档最大支持 5 MiB。')
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as error:
        raise ValueError('Word 文档传输格式不正确，请重新选择文件。') from error
    if len(raw) > MAX_DOCX_BYTES:
        raise ValueError('Word 文档最大支持 5 MiB。')
    try:
        with ZipFile(BytesIO(raw)) as archive:
            part = archive.getinfo('word/document.xml')
            if part.file_size > MAX_MARKUP_BYTES:
                raise ValueError('Word 文档正文超出读取上限。')
            with archive.open(part) as stream:
                xml = stream.read(MAX_MARKUP_BYTES + 1)
        if len(xml) > MAX_MARKUP_BYTES:
            raise ValueError('Word 文档正文超出读取上限。')
        root = ElementTree.fromstring(xml)
    except (BadZipFile, KeyError, RuntimeError, ElementTree.ParseError) as error:
        raise ValueError('无法读取此 Word 文档，请选择有效的 .docx 文件。') from error
    paragraphs = []
    for paragraph in root.iter(WORD_NS + 'p'):
        text = ''.join(node.text or '' for node in paragraph.iter(WORD_NS + 't')).strip()
        if text:
            paragraphs.append(text)
    if not paragraphs:
        raise ValueError('Word 文档中没有可导入的文字。')
    return {'title': paragraphs[0], 'text': '\n\n'.join(paragraphs)}
