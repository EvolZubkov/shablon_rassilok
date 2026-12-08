"""Размеры текста и таблиц встречи в RTF для Outlook 2013."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))

from meeting_rtf_layout import fix_layout  # noqa: E402


def _tag(html: str) -> bytes:
    return b'{\\*\\htmltag0 ' + html.encode('latin-1') + b'}'


def test_font_size_taken_from_html_element():
    rtf = (_tag('<td style="font-size:14px;">') + b'\\pard\\plain{\\f2\\fs16 text}'
           + _tag('</TD>') + b'{\\f2\\fs16 tail}')
    fixed, changes = fix_layout(rtf)
    assert b'\\fs21 text' in fixed
    assert b'\\fs16 tail' in fixed, 'after </td> font-size is unknown, keep Exchange value'
    assert changes == 1


def test_spacer_font_left_and_exact_line_height_added():
    rtf = (_tag('<td style="font-size:1px; line-height:16px;">')
           + b'\\pard\\intbl{\\f2\\fs1\\~}' + _tag('</TD>'))
    fixed, _ = fix_layout(rtf)
    assert b'\\pard\\sl-240\\slmult0\\intbl' in fixed
    assert b'\\fs1\\~' in fixed


def test_percent_line_height_uses_font_size():
    rtf = _tag('<td style="font-size:20px; line-height:120%;">') + b'\\pard x'
    fixed, _ = fix_layout(rtf)
    assert b'\\sl-360\\slmult0' in fixed  # 20px * 1.2 = 24px = 360 twips


def test_paragraph_with_picture_gets_no_exact_line_height():
    rtf = (_tag('<td style="line-height:1px;"><img src="cid:a" width="40">')
           + b'\\pard\\plain\\objattph  ' + _tag('</TD>'))
    fixed, _ = fix_layout(rtf)
    assert b'\\sl-' not in fixed


def test_nested_row_boundaries_rebuilt_from_cell_widths():
    rtf = (_tag('<table width="600">')
           + _tag('<tr><td width="10">') + b'\\pard a\\nestcell' + _tag('</TD>')
           + _tag('<td style="padding:0 6px;">') + b'\\pard b\\nestcell' + _tag('</TD>')
           + _tag('</TR>') + b'{\\*\\nesttableprops\\trowd\\clpadl48\\cellx120\\cellx8856\\nestrow}'
           + _tag('</Table>'))
    fixed, _ = fix_layout(rtf)
    assert b'\\cellx150 \\cellx9000 ' in fixed
    assert b'\\clpadl60 ' in fixed


def test_row_without_html_widths_is_scaled_and_clamped():
    rtf = (_tag('<table width="400">') + b'\\trowd\\cellx216\\cellx8856'
           + _tag('<tr><td colspan="2">') + b'x\\cell\\row')
    fixed, _ = fix_layout(rtf)
    assert b'\\cellx270 \\cellx6000 ' in fixed


def test_table_in_centered_cell_is_centered():
    rtf = (_tag('<table width="100%"><tr><td align="center"><table width="600">')
           + b'\\trowd\\cellx8856' + _tag('<tr><td>') + b'x\\cell\\row')
    fixed, _ = fix_layout(rtf)
    assert b'\\trowd\\trqc\\cellx9000 ' in fixed


def test_table_in_plain_cell_is_not_centered():
    rtf = (_tag('<table width="100%"><tr><td><table width="600">')
           + b'\\trowd\\cellx8856' + _tag('<tr><td>') + b'x\\cell\\row')
    fixed, _ = fix_layout(rtf)
    assert b'\\trqc' not in fixed


def test_nonesttables_tab_removed():
    rtf = b'a\\nestcell{\\nonesttables\\tab}b'
    fixed, changes = fix_layout(rtf)
    assert fixed == b'a\\nestcellb'
    assert changes == 1


def test_escaped_backslash_and_unrelated_words_untouched():
    rtf = _tag('<td style="font-size:14px;">') + b'\\\\fs16 \\fswiss \\pardirnatural'
    fixed, changes = fix_layout(rtf)
    assert fixed == rtf
    assert changes == 0
