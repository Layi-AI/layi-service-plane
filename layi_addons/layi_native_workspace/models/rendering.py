# Copyright 2026 Layi
# SPDX-License-Identifier: LGPL-3.0-or-later
"""Small safe Markdown subset; raw HTML never bypasses native sanitization."""
import html
import re


BLOCK = re.compile(r'^(#{1,3}) +(.+)$|^(&gt;|\*) +(.+)$')


def render_markdown(text):
    escaped = html.escape(text, quote=True)
    escaped = re.sub(r'[*][*]([^*\n\r]{1,2000})[*][*]', r'<strong>\1</strong>', escaped)
    escaped = re.sub(r'`([^`\n\r]{1,2000})`', r'<code>\1</code>', escaped)
    escaped = re.sub(r'^### +', '<h3>', escaped, flags=re.MULTILINE)
    escaped = re.sub(r'^## +', '<h2>', escaped, flags=re.MULTILINE)
    escaped = re.sub(r'^# +', '<h1>', escaped, flags=re.MULTILINE)
    paragraphs = re.split(r'\r?\n|\r', escaped)
    return ''.join(f'<p>{section.replace(chr(10), "<br />")}</p>' for section in paragraphs)
