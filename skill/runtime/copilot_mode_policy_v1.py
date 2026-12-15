"""Read the Copilot author's mode limits; no project-only fixed-job adapter."""
from pathlib import Path
import json
import re
import unicodedata


def mode_reason(data, mode):
    if mode not in ('normal', 'challenge'):
        return ''
    doc = data.get('doc') or {}
    title = unicodedata.normalize('NFKC', str(doc.get('title') or ''))
    details = unicodedata.normalize('NFKC', str(doc.get('details') or ''))
    text = re.sub(r'\s+', '', title + '\n' + details).lower()
    if mode == 'challenge':
        terms = ('仅普通', '只限普通', '只适用普通', '只支持普通', '普通专用',
                 '不支持突袭', '不适用突袭', '不能打突袭', '突袭不可用',
                 'normalonly', 'normal-only')
        # A title explicitly naming the normal edition is not a generic job.
        title_only = bool(re.search(r'(?:普通版|普通关)(?:\s|$)', title))
        if any(word in text for word in terms) or title_only:
            return '作业明确仅适用普通模式，不能用于突袭'
    elif any(word in text for word in ('仅突袭', '只限突袭', '只适用突袭',
                                      '只支持突袭', '突袭专用', 'challengeonly')):
        return '作业明确仅适用突袭模式，不能用于普通'
    return ''


def file_reason(path, mode):
    with Path(path).open(encoding='utf-8-sig') as stream:
        return mode_reason(json.load(stream), mode)
