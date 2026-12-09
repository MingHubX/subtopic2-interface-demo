import base64
from email.message import Message
from io import BytesIO
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from xiaohongshu_import import WechatRedirect, read_docx, read_wechat, wechat_url


class XiaohongshuArticleImportTests(unittest.TestCase):
    def test_public_article_extracts_title_and_body(self):
        markup = '''<meta property="og:title" content="小红书 &amp; 长文">
            <p>页面导航</p><div id="js_content"><section>开头<br>下一行</section>
            <style>css</style><p>正文<strong>保留</strong></p><script>script</script></div>
            <p>页面页脚</p>'''.encode()
        headers = Message()
        headers['Content-Type'] = 'text/html; charset=utf-8'
        response = BytesIO(markup)
        response.headers = headers
        opener = Mock()
        opener.open.return_value = response
        with patch('xiaohongshu_import.build_opener', return_value=opener):
            article = read_wechat('https://mp.weixin.qq.com/s/example#fragment')
        self.assertEqual(article, {
            'title': '小红书 & 长文', 'text': '开头\n下一行\n正文保留',
            'source_url': 'https://mp.weixin.qq.com/s/example',
        })

    def test_wechat_import_accepts_only_public_article_urls(self):
        self.assertEqual(wechat_url('https://mp.weixin.qq.com/s?mid=1'), 'https://mp.weixin.qq.com/s?mid=1')
        for url in ('http://mp.weixin.qq.com/s', 'https://www.example.org/s', 'https://mp.weixin.qq.com/home'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                wechat_url(url)

    def test_wechat_verification_redirect_prompts_for_manual_import(self):
        with self.assertRaisesRegex(ValueError, '微信要求验证'):
            WechatRedirect().redirect_request(None, None, 302, '', {}, 'https://mp.weixin.qq.com/mp/wappoc_appmsgcaptcha')

    def test_docx_import_uses_document_paragraphs(self):
        buffer = BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('word/document.xml', '''
            <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
              <w:body><w:p><w:r><w:t>文章标题</w:t></w:r></w:p><w:p>
                <w:r><w:t>第一句话</w:t></w:r><w:r><w:t>，第二句话。</w:t></w:r>
              </w:p></w:body>
            </w:document>''')
        encoded = base64.b64encode(buffer.getvalue()).decode()
        self.assertEqual(read_docx(encoded), {'title':'文章标题', 'text':'文章标题\n\n第一句话，第二句话。'})

    def test_invalid_document_returns_a_readable_error(self):
        with self.assertRaisesRegex(ValueError, '有效的 .docx'):
            read_docx(base64.b64encode(b'not a document').decode())
