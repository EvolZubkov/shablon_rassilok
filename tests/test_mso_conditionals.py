"""Условные комментарии Outlook: оставить одну версию блока с подложкой."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from mso_conditionals import keep_outlook_version, keep_plain_version  # noqa: E402

BLOCK = ('<p>до</p><!--[if !mso]><!--><tr>обычная</tr><!--<![endif]-->'
         '<!--[if mso]><tr>outlook</tr><![endif]--><p>после</p>')


def test_outlook_version_is_kept_without_comments():
    assert keep_outlook_version(BLOCK) == '<p>до</p><tr>outlook</tr><p>после</p>'


def test_plain_version_is_kept_without_comments():
    assert keep_plain_version(BLOCK) == '<p>до</p><tr>обычная</tr><p>после</p>'


def test_html_without_conditionals_is_unchanged():
    html = '<table><tr><td>«текст»</td></tr></table>'
    assert keep_outlook_version(html) == html
    assert keep_plain_version(html) == html


def test_nested_blocks_keep_only_one_version_at_every_level():
    inner = '<!--[if !mso]><!-->in-plain<!--<![endif]--><!--[if mso]>in-mso<![endif]-->'
    html = (f'<!--[if !mso]><!-->out-plain[{inner}]<!--<![endif]-->'
            f'<!--[if mso]>out-mso[{inner}]<![endif]-->')
    assert keep_outlook_version(html) == 'out-mso[in-mso]'
    assert keep_plain_version(html) == 'out-plain[in-plain]'
