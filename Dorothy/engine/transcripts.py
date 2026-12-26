"""Pure, bounded extraction from already selected local text.

Only strings enter and leave here. No paths, requests, speech recognition,
database access, actions or evaluation. The result is still UNREVIEWED text;
the normal user-confirmed file admission must screen it just like a TXT file.
"""
import json
import re
import unicodedata


class TranscriptError(ValueError):
    """Fixed explanations only: never expose text or paths through errors."""


MAX_TEXT = 12000
MAX_CUES = 240
MAX_ITEMS = 60
MAX_CUE = 600
MAX_ITEM = 1200
_SIZE = '整份文稿和提取后的正文均限 12,000 字，请分段整理后再试。'
_STRUCTURE = '仅支持纯文本摘要：每条只含 text 或 summary，可另含 title。'
_TIMING = '字幕时间码异常。请核对分隔符、起止时间和先后顺序。'
_TOO_MUCH = '文稿包含过多重复或低信息量片段，请整理后重试。'
_MARKUP = '字幕含不支持的标记或指令，请先导出普通文字字幕。'
_INVALID = '文稿含异常字符或隐藏控制符，请检查 UTF-8 文本。'
_LINK = '仅接收直接写出的纯文字，请移除链接、路径、脚本或嵌入内容。'
_REFERENCE = re.compile(
    r'(?:https?|ftp|ftps|file|javascript|vbscript|smb|mailto|data)\s*:|://|www\.|'
    r'\\|(?<![0-9])/|/(?![0-9])|[<>]|'
    r'(?:^|\s)[^ \n]{1,64}\.(?:txt|md|srt|vtt|jsonl?|html?|exe|bat|cmd|ps1|zip|py)(?=$|[\s，。;；,])',
    re.I
)
_REPEAT = re.compile(r'(.)\1{9,}|(.{2,20})\2{6,}')
_SRT = re.compile(r'([0-9]{2}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})')
_VTT = re.compile(r'(?:([0-9]{2}):)?([0-5][0-9]):([0-5][0-9])\.([0-9]{3})')
_FIELDS = {
    'align': re.compile(r'start|center|middle|end|left|right'),
    'line': re.compile(r'auto|-?[0-9]{1,2}|(?:100|[0-9]{1,2})%'),
    'size': re.compile(r'(?:100|[0-9]{1,2})%'),
    'position': re.compile(r'(?:100|[0-9]{1,2})%'),
    'vertical': re.compile(r'rl|lr'),
}
_ENTITIES = {'&amp;': '&', '&nbsp;': ' ', '&quot;': '"', '&apos;': "'"}
_ENTITY = re.compile(r'&(?:#[xX]?[a-fA-F0-9]+|[a-zA-Z][a-zA-Z0-9]{1,30});')


def _require(ok, message):
    if not ok:
        raise TranscriptError(message)


def _characters(s):
    _require(not any(c not in '\r\n\t' and (
        unicodedata.category(c) in ('Cc', 'Cf', 'Cs', 'Co', 'Zl', 'Zp') or c == '\ufffd'
    ) for c in s), _INVALID)


def _size(s):
    # Match both the Python inbox bound and the desktop's UTF-16 field.
    _require(len(s) <= MAX_TEXT and len(s.encode('utf-16-le')) <= MAX_TEXT * 2, _SIZE)


def _plain(s):
    folded = unicodedata.normalize('NFKC', s)
    _require(not _REFERENCE.search(folded) and not _ENTITY.search(folded)
             and not folded.lstrip().startswith(('{', '~~~', '\x60\x60\x60')), _LINK)
    return ' '.join(s.split())


def _spacing(left, right):
    if not left or not right or left[-1] in '。！？；，：、' or right[0] in '。！？；，：、.?!,;:':
        return ''
    if '\u3400' <= left[-1] <= '\u9fff' and '\u3400' <= right[0] <= '\u9fff':
        return ''
    return ' '


def _signature(s):
    clean = re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', s).casefold())
    _require(clean and not _REPEAT.search(clean), _TOO_MUCH)
    return clean


def _repetitions(keys):
    seen = {}
    for key in keys:
        seen[key] = seen.get(key, 0) + 1
    duplicates = len(keys) - len(seen)
    _require(max(seen.values(), default=0) <= 3 and not (duplicates >= 3 and duplicates * 2 >= len(keys)),
             _TOO_MUCH)


def _clock(raw, web):
    match = (_VTT if web else _SRT).fullmatch(raw)
    _require(match is not None, _TIMING)
    h, m, sec, ms = (int(piece or 0) for piece in match.groups())
    return ((h * 60 + m) * 60 + sec) * 1000 + ms


def _interval(line, web):
    pieces = line.split()
    _require(len(line) <= 192 and 3 <= len(pieces) <= (8 if web else 3) and pieces[1] == '-->', _TIMING)
    start, end = _clock(pieces[0], web), _clock(pieces[2], web)
    _require(0 <= start < end <= 86400000 and end - start <= 300000, _TIMING)
    used = set()
    for token in pieces[3:]:
        key, _, value = token.partition(':')
        _require(key not in used and key in _FIELDS and _FIELDS[key].fullmatch(value), _MARKUP)
        used.add(key)
    return start, end


def _unescape(match):
    value = _ENTITIES.get(match[0])
    _require(value is not None, _MARKUP)
    return value


def _cue_text(lines, web, start, end):
    _require(1 <= len(lines) <= 6, '每条字幕需要 1 到 6 行正文，条目之间用空行分隔。')
    value = '\n'.join(lines)
    _require(len(value) <= 1200, '单条字幕过长，请分段。')
    # A tiny allowlist, not a browser or an HTML sanitizer. An unrecognized
    # token fails the whole document rather than dropping unknown content.
    stack, result = [], []
    pos, tags, stamp = 0, 0, start - 1
    while pos < len(value):
        opening = value.find('<', pos)
        if opening == -1:
            result.append(value[pos:])
            break
        closing = value.find('>', opening + 1, opening + 66)
        tags += 1
        _require(closing != -1 and tags <= 96, _MARKUP)
        result.append(value[pos:opening])
        tag = value[opening + 1:closing]
        if web and _VTT.fullmatch(tag):
            tick = _clock(tag, True)
            _require(stamp < tick < end, _TIMING)
            stamp = tick
        elif tag.startswith('/'):
            _require(stack and tag[1:] == stack.pop(), _MARKUP)
        else:
            allowed = tag in ('b', 'i', 'u') or (web and re.fullmatch(r'c(?:\.[a-zA-Z0-9_-]{1,16}){0,3}', tag))
            _require(allowed and len(stack) < 5, _MARKUP)
            stack.append(tag.partition('.')[0])
        pos = closing + 1
    _require(not stack, _MARKUP)
    plain = ''
    for part in _ENTITY.sub(_unescape, ''.join(result)).split('\n'):
        part = part.strip()
        plain += _spacing(plain, part) + part
    plain = _plain(plain)
    _require(0 < len(plain) <= MAX_CUE, '单条字幕需要 1 至 600 字正文。')
    return plain


def _header(block):
    lines = block.split('\n')
    _require(lines[0].strip() == 'WEBVTT', 'VTT 文件要以 WEBVTT 和空行开头。')
    seen = set()
    for line in lines[1:]:
        key, _, value = line.partition(':')
        known = ((key == 'Kind' and value.strip() in ('captions', 'subtitles'))
                 or (key == 'Language' and re.fullmatch(r'[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8}){0,3}', value.strip())))
        _require(key not in seen and known, _MARKUP)
        seen.add(key)


def _cues(text, web):
    blocks = re.split(r'\n(?:[ \t]*\n)+', text)
    if web:
        _header(blocks.pop(0))
    _require(1 <= len(blocks) <= MAX_CUES, '每份字幕需有 1 到 240 条有效字幕。')
    last_number = None
    numbered = None
    ids = set()
    previous_start, previous_end = -1, -1
    for block in blocks:
        lines = [line.strip() for line in block.split('\n')]
        _require(2 <= len(lines) <= 8, '字幕缺少正文或分段错误，条目之间请留空行。')
        has_id = '-->' not in lines[0]
        if not web:
            _require(numbered is None or has_id == numbered, 'SRT 序号格式不一致。')
            numbered = has_id
        if has_id:
            ident = lines.pop(0)
            if web:
                _require(re.fullmatch(r'[a-zA-Z0-9_-]{1,32}', ident)
                         and ident not in ('WEBVTT', 'STYLE', 'REGION', 'NOTE') and ident not in ids,
                         'VTT 标识异常或含有说明、样式等非正文段落。')
                ids.add(ident)
            else:
                _require(re.fullmatch(r'[0-9]{1,6}', ident), 'SRT 序号需要是连续的数字。')
                _require(last_number is None or int(ident) == last_number + 1, 'SRT 序号不连续。')
                last_number = int(ident)
        start, end = _interval(lines.pop(0), web)
        _require(start > previous_start and end >= previous_end, _TIMING)
        previous_start, previous_end = start, end
        yield start, end, _cue_text(lines, web, start, end)


def _overlap(left, right):
    """Only an exact local suffix/prefix can be removed, never fuzzy speech."""
    if left == right:
        return len(right)
    for n in range(min(len(left), len(right)), 1, -1):
        if not left.endswith(right[:n]):
            continue
        if sum(c.isalnum() for c in right[:n]) < 2:
            continue
        # A common English word ending is not the start of another word.
        if (n < len(left) and left[-n - 1].isascii() and left[-n - 1].isalnum()
                and right[0].isascii() and right[0].isalnum()):
            continue
        if (n < len(right) and right[n - 1].isascii() and right[n - 1].isalnum()
                and right[n].isascii() and right[n].isalnum()):
            continue
        return n
    return 0


def _subtitle(text, web):
    paragraphs, keys = [], []
    current, previous = '', ''
    end = -1
    for start, stop, body in _cues(text, web):
        keys.append(_signature(body))
        gap = start - end
        overlap = _overlap(previous, body) if previous and gap <= 1500 else 0
        new = body[overlap:]
        previous, end = body, stop
        if not new.strip():
            continue
        if current and ((gap >= 2000 and len(current) >= 32) or len(current) + 1 + len(new) > MAX_ITEM
                        or (len(current) >= 360 and current.endswith(('。', '！', '？', '.', '!', '?')))):
            paragraphs.append(current)
            current = ''
        if not overlap:
            current += _spacing(current, new)
        current += new
    if current:
        paragraphs.append(current)
    _repetitions(keys)
    _require(1 <= len(paragraphs) <= MAX_ITEMS, '字幕段落过多，请拆成更短的文稿。')
    return '\n\n'.join(_plain(s) for s in paragraphs)


def _no_scalar(_):
    raise TranscriptError(_STRUCTURE)


def _unique(pairs):
    _require(len(pairs) <= 2, _STRUCTURE)
    data = dict(pairs)
    _require(len(data) == len(pairs), 'JSON 含重复字段，请只保留一个值。')
    return data


def _read_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=_unique, parse_int=_no_scalar,
                          parse_float=_no_scalar, parse_constant=_no_scalar)
    except TranscriptError:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise TranscriptError('JSON 结构不完整或层级过深，请核对格式。') from None


def _field(value, limit):
    _require(type(value) is str and 0 < len(value) <= limit, _STRUCTURE)
    _characters(value)
    clean = _plain(value)
    _require(clean, _STRUCTURE)
    return clean


def _summaries(text, lines):
    if lines:
        records = text.split('\n')
        _require(1 <= len(records) <= MAX_ITEMS, '每份 JSONL 限 1 至 60 行摘要。')
        items = [_read_json(line) for line in records]
    else:
        items = _read_json(text)
        if type(items) is dict and set(items) == {'items'}:
            items = items['items']
    _require(type(items) is list and 1 <= len(items) <= MAX_ITEMS, 'JSON 需要包含 1 至 60 条摘要的数组。')
    paragraphs, keys = [], []
    for item in items:
        _require(type(item) is dict and set(item) - {'title'} in ({'text'}, {'summary'}), _STRUCTURE)
        content = _field(item.get('text', item.get('summary')), MAX_ITEM)
        title = _field(item['title'], 100) if 'title' in item else ''
        complete = (title + '：' if title else '') + content
        _require(len(complete) <= MAX_ITEM, '单条摘要连同标题请控制在 1,200 字以内。')
        keys.append(_signature(content))
        paragraphs.append(complete)
    _repetitions(keys)
    return '\n\n'.join(paragraphs)


def parse(fmt, text):
    """Extract a plain, untrusted preview without reading or writing anything."""
    _require(type(fmt) is str and len(fmt) <= 6, '请选择 SRT、VTT、JSON 或 JSONL 文稿。')
    kind = fmt.removeprefix('.')
    _require(kind in ('srt', 'vtt', 'json', 'jsonl'), '请选择 SRT、VTT、JSON 或 JSONL 文稿。')
    _require(type(text) is str and len(text) <= MAX_TEXT, _SIZE)
    text = text.removeprefix('\ufeff')
    _characters(text)
    _size(text)
    raw = text.replace('\r\n', '\n').replace('\r', '\n').strip()
    _require(raw, '文稿中没有正文。')
    if kind in ('srt', 'vtt'):
        result = _subtitle(raw, kind == 'vtt')
    else:
        result = _summaries(raw, kind == 'jsonl')
    _size(result)
    _signature(result)
    return result
