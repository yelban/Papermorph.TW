#!/usr/bin/env python3
"""Check Traditional Chinese (Taiwan) book files for leftover Simplified Chinese or Mainland phrasing.

    python3 check_zhtw.py site/<book>/ content/<book>/
    python3 check_zhtw.py content/<book>/ch01/narration.zh-TW.json --chars-only
    python3 check_zhtw.py --selftest

Runs local OpenCC (default: /opt/homebrew/bin/opencc -c /opt/homebrew/share/opencc/s2twp_jieba.json)
plus a small list of unambiguous Mainland UI/tech terms OpenCC leaves untouched (e.g. 空格鍵, 快捷鍵, 全屏),
and prints every differing span with file, line number and surrounding context. URLs and Japanese lines
(containing hiragana or katakana) are skipped, as are engine copies under lib/.
"""
import argparse
import difflib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_EXTS = {'.html', '.js', '.json', '.md', '.txt'}
SKIP_DIRS = {'.git', '.tts', '.eleven', 'node_modules', '__pycache__', 'vendor'}
SKIP_LIB_FILES = {
    'engine.js', 'engine.css', 'contents.js', 'contents.css',
    'volume.js', 'volume.css', 'units.js', 'units.css', 'math.js', 'mathjax.js',
}

URL_RE = re.compile(r'https?://[^\s"\'<>)\]]+')
KANA_RE = re.compile(r'[\u3040-\u309F\u30A0-\u30FF\u31F0-\u31FF\uFF66-\uFF9F]')
JA_QUOTE_RE = re.compile(r'「[^」\n]*[\u3040-\u30FF][^」\n]*」')
HAN_RE = re.compile(r'[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]')

# OpenCC s2twp converts 台 -> 臺 (Taiwan style prefers 台) and over-rewrites standard Taiwan words like 腳本/類型.
IGNORED_DIFFS = {('台', '臺'), ('為', '爲'), ('裡', '裏'), ('腳本', '指令碼'), ('類型', '型別')}
PROPER_NOUN_RE = re.compile(r'清松手寫體')

# Unambiguous Mainland tech/UI terms that OpenCC s2twp_jieba may leave unchanged.
EXTRA_TERMS = [
    ('空格鍵', '空白鍵'),
    ('快捷鍵', '快速鍵'),
    ('全屏', '全螢幕'),
    ('鼠標', '滑鼠'),
    ('打印機', '印表機'),
    ('在線', '線上'),
    ('移動設備', '行動裝置'),
    ('鏈接', '連結'),
    ('兼容', '相容'),
    ('調試', '除錯'),
    ('拖拽', '拖曳'),
    ('撤銷', '復原'),
    ('視頻', '影片'),
    ('音頻', '音訊'),
    ('軟件', '軟體'),
    ('硬件', '硬體'),
    ('屏幕', '螢幕'),
    ('默認', '預設'),
    ('回車鍵', 'Enter 鍵'),
]
EXTRA_RE = re.compile('|'.join(re.escape(src) for src, _ in EXTRA_TERMS))
EXTRA_MAP = dict(EXTRA_TERMS)


def find_opencc(explicit: str | None) -> str:
    candidates = [explicit, shutil.which('opencc'), '/opt/homebrew/bin/opencc', '/usr/local/bin/opencc', '/usr/bin/opencc']
    for c in candidates:
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return c
    sys.exit('opencc not found; install with: brew install opencc (or pass --opencc PATH)')


def find_config(explicit: str | None, chars_only: bool) -> str:
    if explicit:
        if Path(explicit).is_file():
            return explicit
        sys.exit(f'opencc config not found: {explicit}')
    names = ('s2tw_jieba.json', 's2tw.json') if chars_only else ('s2twp_jieba.json', 's2twp.json')
    dirs = ('/opt/homebrew/share/opencc', '/usr/local/share/opencc', '/usr/share/opencc')
    for name in names:
        for d in dirs:
            p = Path(d) / name
            if p.is_file():
                return str(p)
    return names[-1]   # fall back to OpenCC's built-in config search


def mask_line(line: str) -> str:
    """Blank out URLs and Japanese text so OpenCC does not flag them."""
    if KANA_RE.search(line):
        # If the line has Japanese quotes inside Chinese prose, only mask the quoted Japanese;
        # if kana still remains outside quotes, skip the whole line as Japanese.
        stripped = JA_QUOTE_RE.sub(lambda m: ' ' * len(m.group(0)), line)
        if KANA_RE.search(stripped):
            return ''
        line = stripped
    line = URL_RE.sub(lambda m: ' ' * len(m.group(0)), line)
    return PROPER_NOUN_RE.sub(lambda m: ' ' * len(m.group(0)), line)


def run_opencc(text: str, opencc_bin: str, config: str) -> str:
    proc = subprocess.run([opencc_bin, '-c', config], input=text, text=True, capture_output=True)
    if proc.returncode != 0:
        sys.exit(f'{opencc_bin} -c {config} failed ({proc.returncode}): {proc.stderr.strip()}')
    return proc.stdout


def context_snippet(line: str, start: int, end: int, pad: int = 12) -> str:
    a, b = max(0, start - pad), min(len(line), end + pad)
    pre = '…' if a > 0 else ''
    suf = '…' if b < len(line) else ''
    return f'{pre}{line[a:b].strip()}{suf}'


def check_text(text: str, label: str, opencc_bin: str, config: str, chars_only: bool = False) -> list[dict]:
    orig_lines = text.splitlines()
    masked_lines = [mask_line(line) for line in orig_lines]
    if not any(HAN_RE.search(line) for line in masked_lines):
        return []
    converted_lines = run_opencc('\n'.join(masked_lines), opencc_bin, config).splitlines()
    if len(converted_lines) < len(masked_lines):
        converted_lines += [''] * (len(masked_lines) - len(converted_lines))

    findings = []
    for lineno, (orig, masked, conv) in enumerate(zip(orig_lines, masked_lines, converted_lines), 1):
        if not masked:
            continue
        if masked != conv:
            ops = difflib.SequenceMatcher(None, masked, conv).get_opcodes()
            merged = []
            for op in ops:
                tag, i1, i2, j1, j2 = op
                if tag == 'equal':
                    # Bridge a 1-char shared Han character between two edits (e.g. 鼠標 -> 滑鼠).
                    if merged and i2 - i1 == 1 and HAN_RE.match(masked[i1:i2]):
                        merged.append(op)
                    else:
                        merged.append(op)
                else:
                    if len(merged) >= 2 and merged[-1][0] == 'equal' and merged[-1][2] - merged[-1][1] == 1 and HAN_RE.match(masked[merged[-1][1]:merged[-1][2]]) and merged[-2][0] != 'equal':
                        _, pi1, _, pj1, _ = merged[-2]
                        merged[-2:] = [('replace', pi1, i2, pj1, j2)]
                    else:
                        merged.append(op)
            for tag, i1, i2, j1, j2 in merged:
                if tag == 'equal':
                    continue
                before, after = masked[i1:i2], conv[j1:j2]
                if (before, after) in IGNORED_DIFFS:
                    continue
                if before.replace('台', '臺') == after:
                    continue
                findings.append({
                    'file': label, 'line': lineno, 'before': before, 'after': after,
                    'source': 'opencc', 'context': context_snippet(orig, i1, i2),
                })
        if not chars_only:
            for m in EXTRA_RE.finditer(conv):
                before = m.group(0)
                findings.append({
                    'file': label, 'line': lineno, 'before': before, 'after': EXTRA_MAP[before],
                    'source': 'term', 'context': context_snippet(orig, m.start(), m.end()),
                })
    return findings


def collect_files(paths: list[str], exts: set[str]) -> list[Path]:
    out = []
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            sys.exit(f'path not found: {raw}')
        if p.is_file():
            out.append(p)
            continue
        for root, dirs, files in os.walk(p):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            rp = Path(root)
            for name in sorted(files):
                fp = rp / name
                if fp.suffix.lower() not in exts:
                    continue
                if rp.name == 'lib' and name in SKIP_LIB_FILES:
                    continue
                out.append(fp)
    return out


def selftest(opencc_bin: str, config: str):
    clean = (
        '這是一堂台灣數學課，舞台上的隨堂測驗可以按空白鍵播放，按鍵盤快速鍵切換全螢幕。\n'
        '網址保留原樣：https://example.com/软件/视频\n'
        '日文句略過：授業アニメーション、確認問題と練習。\n'
        '中文裡引用日文「図書館」也略過，但後面台灣繁體正常。\n'
    )
    got_clean = check_text(clean, '<clean>', opencc_bin, config)
    assert not got_clean, f'expected 0 findings on clean zh-TW text, got: {got_clean}'

    dirty = (
        '软件和视频信息需要优化。\n'
        '按空格键或快捷键打开全屏。\n'
        '這是繁體寫法的空格鍵、快捷鍵與鼠標。\n'
    )
    got_dirty = check_text(dirty, '<dirty>', opencc_bin, config)
    pairs = {(f['before'], f['after']) for f in got_dirty}
    for want_after in ('軟體', '影片', '資訊', '最佳', '空白鍵', '快速鍵', '全螢幕', '滑鼠'):
        assert any(want_after in after for _, after in pairs), f'missed suggestion {want_after!r} in {got_dirty}'
    print(f'check_zhtw selftest: ok ({len(got_dirty)} sample issues caught, clean/URL/ja ignored)')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('paths', nargs='*', help='files or directories to check')
    ap.add_argument('--opencc', help='path to the opencc binary')
    ap.add_argument('--config', help='path to an OpenCC json config (default: s2twp_jieba.json)')
    ap.add_argument('--chars-only', action='store_true', help='check Simplified characters only (s2tw_jieba.json), skip phrase checks')
    ap.add_argument('--ext', default=','.join(sorted(DEFAULT_EXTS)), help='comma-separated file extensions to scan in directories')
    ap.add_argument('--selftest', action='store_true', help='run built-in self-tests and exit')
    args = ap.parse_args()

    opencc_bin = find_opencc(args.opencc)
    config = find_config(args.config, args.chars_only)

    if args.selftest:
        selftest(opencc_bin, config)
        return
    if not args.paths:
        ap.error('give at least one file or directory, or pass --selftest')

    exts = {e if e.startswith('.') else f'.{e}' for e in args.ext.split(',') if e.strip()}
    files = collect_files(args.paths, exts)
    if not files:
        sys.exit(f'no matching files found under: {", ".join(args.paths)}')

    total = 0
    for fp in files:
        try:
            text = fp.read_text(encoding='utf-8')
        except UnicodeDecodeError:
            print(f'WARNING {fp}: skipped (not valid UTF-8)', file=sys.stderr)
            continue
        findings = check_text(text, str(fp), opencc_bin, config, chars_only=args.chars_only)
        for f in findings:
            total += 1
            print(f"{f['file']}:{f['line']}: {f['before']} -> {f['after']}  [{f['source']}]  |  {f['context']}")

    if total:
        print(f'\nfound {total} possible zh-TW issue(s) across {len(files)} file(s) (review context before replacing)')
        sys.exit(1)
    print(f'ok: {len(files)} file(s) checked, 0 zh-TW issues')


if __name__ == '__main__':
    main()
