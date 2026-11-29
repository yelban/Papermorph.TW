#!/usr/bin/env python3
"""Captions and marks from narration text, without a voice: tts.py's text rules for each script it supports.

    python3 .github/scripts/check_tts_text.py

The spoken words a voice would return are written out by hand here, so the check needs no network and no audio.
"""
import ast
import importlib.util
import pathlib
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("tts", ROOT / ".claude/skills/papermorph/scripts/tts.py")
tts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tts)

failures = []


def check(name, got, want):
    if got != want:
        failures.append(f"{name}:\n  got  {got!r}\n  want {want!r}")


def words_at(clean, seconds):
    """(time, word) pairs for the text's space-separated words, as a voice's word boundaries would give them."""
    return list(zip(seconds, [w.strip(".?!؟،") for w in clean.split()]))


# Arabic: a question ends with the Arabic question mark (؟), which must close its caption like "?" does.
raw = "مساحة المستطيل تساوي الطول في العرض. ما مساحة [[q]]مستطيل طوله خمسة؟ الجواب [[a]]عشرون."
clean, marks, _ = tts.split_marks(raw)
words = words_at(clean, [0.0, 0.5, 1.0, 1.4, 1.7, 2.0, 3.0, 3.4, 3.8, 4.2, 4.8, 5.6, 6.1])
check("Arabic captions split at ؟", [text for _, text in tts.caption_cues(clean, words)],
      ["مساحة المستطيل تساوي الطول في العرض.", "ما مساحة مستطيل طوله خمسة؟", "الجواب عشرون."])
check("Arabic caption starts", [t for t, _ in tts.caption_cues(clean, words)], [0.0, 3.0, 5.6])
check("Arabic marks land on their words", tts.mark_times(clean, marks, words), {"q": 3.8, "a": 6.1})

# English stays as it was.
clean, marks, _ = tts.split_marks("One idea. Is it [[w]]true? Yes.")
words = words_at(clean, [0.0, 0.4, 1.0, 1.2, 1.4, 2.0])
check("English captions", [text for _, text in tts.caption_cues(clean, words)], ["One idea.", "Is it true?", "Yes."])

# {{shown|spoken}}: the voice gets the spoken form, the captions the shown one, and the marks still land.
clean, marks, shown = tts.split_marks("Call it {{Safety-II|Safety Two}}. [[w]]{{IT|I T}} teams know it.")
check("respelling: the voice reads the spoken form", clean, "Call it Safety Two. I T teams know it.")
words = words_at(clean, [0.0, 0.3, 0.5, 0.9, 1.5, 1.7, 1.9, 2.3, 2.6])
check("respelling: captions show the written form",
      [text for _, text in tts.respell(tts.caption_cues(clean, words), shown)], ["Call it Safety-II.", "IT teams know it."])
check("respelling: marks land on spoken words", tts.mark_times(clean, marks, words), {"w": 1.5})

# A pair respells its own words only: twice is no warning, and the same words said plainly keep their spelling.
clean, marks, shown = tts.split_marks("Then two more. Pick {{2|two}} and {{2|two}}.")
words = words_at(clean, [0.0, 0.3, 0.6, 1.0, 1.3, 1.6, 1.9])
check("respelling: only the pair's own occurrences",
      [text for _, text in tts.respell(tts.caption_cues(clean, words), shown)], ["Then two more.", "Pick 2 and 2."])
# Chinese has no word edges, a backslash in the shown form is kept, and eleven.py's closed-up spaces still match.
clean, _, shown = tts.split_marks("这是{{IT|爱踢}}团队。")
check("respelling: Chinese", [t for _, t in tts.respell(tts.caption_cues(clean, words_at(clean, [0.0])), shown)], ["这是IT团队。"])
check("respelling: a backslash shown as written", tts.respell([[0, "theta."]], tts.split_marks("{{\\theta|theta}}.")[2]),
      [[0, "\\theta."]])
check("respelling: double spaces", tts.respell([[0, "I T teams."]], tts.split_marks("{{IT|I  T}} teams.")[2]), [[0, "IT teams."]])
for bad in ("Say {{IT}} now.", "Say {{IT|[[w]]I T}} now."):   # a stray {{ would be read aloud; a mark inside has no word
    try:
        tts.split_marks(bad)
        failures.append(f"respelling: {bad!r} should stop the voice script")
    except ValueError:
        pass

# A clip that stops early: the voice's last word against the text's, whatever stands around either. A closing quote,
# an ellipsis or the Arabic comma is no difference, vowel marks are none, and a number or Chinese gives no verdict.
for text, spoken, want in [
    ("and then it stopped.", "stopped", None), ("and then it stopped.", "it", "stopped"),
    ("He said \u201cthe end.\u201d", "end.\u201d", None), ("He waited (and waited)\u2026", "waited)\u2026", None),
    ("It ended in 1914.", "1914", None),
    ("ثُمَّ ذَهَبَ إِلَى الْبَيْتِ.", "البيت", None), ("ثم ذهب إلى البيت،", "البيت،", None), ("ثم ذهب إلى البيت.", "ذهب", "البيت"),
    ("这是团队。", "这是", None),
    ("The war began in 1914, and lasted four years.", "1914", "years"),
    ("The war ended in 1914.", "1914", None), ("The war ended in 1914.", "war", "1914"), ("He said 'yes'", "yes", None),
    # Edge's own word lists, measured: one entry for "from 1914 to 1918", a number as written
    ("It lasted from 1914 to 1918.", "from 1914 to 1918", None), ("It lasted from 1914 to 1918.", "1914", "1918"),
    ("Rates rose to 50%.", "50%", None), ("It costs $5.50.", "5", "5.50"), ("انتهت الحرب عام ١٩١٤.", "١٩١٤", None),
    ("الثمن ١٬٠٠٠.", "الثمن", "١٬٠٠٠"), ("It fell from 15 to 5.", "15", "5"), ("It fell from 15 to 5.", "from 15 to 5", None),
    ("The final count is twenty-one.", "one", None), ("They joined NATO.", "Nato", None),
]:
    check(f"cut short: {text!r} ending {spoken!r}", tts.cut_short(text, spoken), want)

# export.py's .srt lines (its two text helpers alone: the module itself needs a browser). A right-to-left mark opens an
# Arabic line; in an Arabic film also one that a Latin name opens; an English line is never touched.
source = (ROOT / ".claude/skills/papermorph/scripts/export.py").read_text(encoding="utf-8")
helpers = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name in ("rtl_letter", "rtl_marked")]
srt = {"unicodedata": unicodedata}
exec(compile(ast.Module(body=helpers, type_ignores=[]), "export.py", "exec"), srt)
check("srt: both helpers found", len(helpers), 2)
check("srt: Arabic line", srt["rtl_marked"]("قال Newton."), "\u200fقال Newton.")
check("srt: Latin-led line in an Arabic film", srt["rtl_marked"]("Newton قال ذلك\nHello.", True), "\u200fNewton قال ذلك\nHello.")
check("srt: Latin-led line in an English film", srt["rtl_marked"]("Newton قال ذلك"), "Newton قال ذلك")
check("srt: English", srt["rtl_marked"]("Chapter 3: 1914."), "Chapter 3: 1914.")
check("srt: an English line quoting one Arabic word, in an Arabic film", srt["rtl_marked"]("The word is كتاب.", True), "The word is كتاب.")
check("Arabic separators", tts.misread_numbers("الثمن ١٬٠٠٠ و١٫٥ و١،٠٠٠ و١،٥ و١٠٠٠ و1.5"),
      [("١٬٠٠٠", "١٠٠٠"), ("١٫٥", "١.٥"), ("١،٠٠٠", "١٠٠٠"), ("١،٥", "١.٥")])
check("Arabic separators that make no one number", tts.misread_numbers("١،٠٠٠،٥ و١٬٠٠٠٬٥ و١٬٠٠٠٫٥ و١٬٠٠٠،٠٠٠ و١٬٠٠٠،٥"),
      [("١،٠٠٠،٥", None), ("١٬٠٠٠٬٥", None), ("١٬٠٠٠٫٥", "١٠٠٠.٥"), ("١٬٠٠٠،٠٠٠", None), ("١٬٠٠٠،٥", "١٠٠٠.٥")])
check("srt: a line the author marked", srt["rtl_marked"]("\u200fقال ذلك\n\u200eNewton قال ذلك", True), "\u200fقال ذلك\n\u200eNewton قال ذلك")

# BCP-47 language tags (zh-TW, zh-Hant-TW): tts.py forced-subtitle detection and eleven.py narration filename parsing.
check("tts foreign voice: zh-TW voice in narration.zh-TW.json",
      tts.is_foreign_voice("zh-TW-HsiaoChenNeural", "content/demo/ch01/narration.zh-TW.json"), False)
check("tts foreign voice: zh-TW voice in narration.zh-Hant-TW.json",
      tts.is_foreign_voice("zh-TW-HsiaoChenNeural", "content/demo/ch01/narration.zh-Hant-TW.json"), False)
check("tts foreign voice: en-US voice in narration.zh-TW.json",
      tts.is_foreign_voice("en-US-AndrewNeural", "content/demo/ch01/narration.zh-TW.json"), True)
check("tts foreign voice: ja-JP voice in narration.zh-TW.json",
      tts.is_foreign_voice("ja-JP-KeitaNeural", "content/demo/ch01/narration.zh-TW.json"), True)
check("tts foreign voice: zh-CN voice in narration.en.json",
      tts.is_foreign_voice("zh-CN-YunxiNeural", "content/demo/ch01/narration.en.json"), True)

eleven_src = (ROOT / ".claude/skills/papermorph/scripts/eleven.py").read_text(encoding="utf-8")
eleven_nodes = [n for n in ast.parse(eleven_src).body
                if (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "LANG_RE" for t in n.targets))
                or (isinstance(n, ast.FunctionDef) and n.name == "narration_language")]
eleven_ns = {"re": re, "pathlib": pathlib, "sys": sys}
exec(compile(ast.Module(body=eleven_nodes, type_ignores=[]), "eleven.py", "exec"), eleven_ns)
check("eleven: narration_language helper found", "narration_language" in eleven_ns, True)
for path, want in [
    ("content/demo/ch01/narration.en.json", ("en", "en")),
    ("content/demo/ch01/narration.zh.json", ("zh", "zh")),
    ("content/demo/ch01/narration.zh-TW.json", ("zh-TW", "zh")),
    ("content/demo/ch01/narration.zh-Hant-TW.json", ("zh-Hant-TW", "zh")),
]:
    check(f"eleven filename: {path}", eleven_ns["narration_language"](path), want)
for bad in ("content/demo/ch01/narration.json", "content/demo/ch01/narration.zh-.json"):
    try:
        eleven_ns["narration_language"](bad)
        failures.append(f"eleven filename: {bad!r} should exit")
    except SystemExit:
        pass

nb_spec = importlib.util.spec_from_file_location("new_book", ROOT / ".claude/skills/papermorph/scripts/new_book.py")
new_book = importlib.util.module_from_spec(nb_spec)
nb_spec.loader.exec_module(new_book)
for lang, want in [
    ("zh-TW", "zh-TW-HsiaoChenNeural"), ("zh-Hant", "zh-TW-HsiaoChenNeural"),
    ("zh-Hant-TW", "zh-TW-HsiaoChenNeural"), ("zh", "zh-CN-YunxiNeural"), ("zh-CN", "zh-CN-YunxiNeural"),
]:
    check(f"new_book voice_for({lang!r})", new_book.voice_for(lang), want)

# Gemini TTS: presets, inline voice|style, custom voices.json overrides, 404 hints, foreign-voice guard, and Whisper alignment.
check("gemini portable preset tw-female", tts.resolve_gemini_voice("tw-female", custom_voices={})[0], "Kore")
check("gemini portable preset tw-teacher", tts.resolve_gemini_voice("tw-teacher", custom_voices={})[0], "Kore")
check("gemini portable preset 台灣女聲 has style", bool(tts.resolve_gemini_voice("台灣女聲", custom_voices={})[1]), True)
check("gemini portable preset tw-male", tts.resolve_gemini_voice("tw-male", custom_voices={})[0], "Charon")
check("gemini portable preset tw-bright", tts.resolve_gemini_voice("tw-bright", custom_voices={})[0], "Aoede")
check("gemini preset riho", tts.resolve_gemini_voice("riho", custom_voices={})[0], "voice_3b5y9u7904gp")
check("gemini preset 太田梨步 has style", bool(tts.resolve_gemini_voice("太田梨步", custom_voices={})[1]), True)
check("gemini preset yusuke with prefix", tts.resolve_gemini_voice("gemini:yusuke", custom_voices={})[0], "voice_qee9zsjjeh6d")
check("gemini inline voice|style", tts.resolve_gemini_voice("voice_abc|Calm tone", custom_voices={}), ("voice_abc", "Calm tone"))
check("gemini explicit style overrides preset", tts.resolve_gemini_voice("riho", "Custom pace", custom_voices={}), ("voice_3b5y9u7904gp", "Custom pace"))
check("gemini custom voices.json overrides builtin preset",
      tts.resolve_gemini_voice("riho", custom_voices={"riho": {"voice": "voice_local999", "style": "Local style"}}),
      ("voice_local999", "Local style"))
check("gemini custom voices.json string voice|style",
      tts.resolve_gemini_voice("host", custom_voices={"host": "Aoede|Warm host"}),
      ("Aoede", "Warm host"))
check("gemini 404 hint triggers for custom voice_id", "voices.json" in tts._gemini_404_hint("voice_abc", "HTTP status: 404"), True)
check("gemini 404 hint silent for prebuilt voice", tts._gemini_404_hint("Kore", "HTTP status: 404"), "")
import json as _json, os as _os2, tempfile as _tf2
with _tf2.TemporaryDirectory() as _vdir:
    _vf = Path(_vdir) / "voices.json"
    _vf.write_text(_json.dumps({"gemini": {"riho": {"voice": "voice_override", "style": "My style"}}}), encoding="utf-8")
    _prev = _os2.environ.get("PAPERMORPH_VOICES")
    _os2.environ["PAPERMORPH_VOICES"] = str(_vf)
    try:
        check("gemini PAPERMORPH_VOICES file override", tts.resolve_gemini_voice("riho"), ("voice_override", "My style"))
    finally:
        if _prev is None:
            _os2.environ.pop("PAPERMORPH_VOICES", None)
        else:
            _os2.environ["PAPERMORPH_VOICES"] = _prev
check("gemini voice with hyphen in style is not foreign",
      tts.is_foreign_voice("voice_qee9zsjjeh6d|understandable for a 12-year-old.", "content/demo/ch01/narration.zh-TW.json"), False)

g_raw = "第一章，分數的加法。[[sub]]我們一起看看 {{1/2|二分之一}} 怎麼加。"
g_clean, g_marks, g_shown = tts.split_marks(g_raw)
fake_whisper = {
    "transcription": [
        {"offsets": {"from": 100, "to": 2600}, "tokens": [
            {"text": "第", "offsets": {"from": 100, "to": 350}},
            {"text": "一", "offsets": {"from": 350, "to": 600}},
            {"text": "章", "offsets": {"from": 600, "to": 900}},
            {"text": "分", "offsets": {"from": 1100, "to": 1400}},
            {"text": "數", "offsets": {"from": 1400, "to": 1700}},
            {"text": "的", "offsets": {"from": 1700, "to": 1950}},
            {"text": "加", "offsets": {"from": 1950, "to": 2250}},
            {"text": "法", "offsets": {"from": 2250, "to": 2600}},
        ]},
        {"offsets": {"from": 3000, "to": 5800}, "tokens": [
            {"text": "[_BEG_]", "offsets": {"from": 3000, "to": 3000}},
            {"text": "我", "offsets": {"from": 3000, "to": 3250}},
            {"text": "們", "offsets": {"from": 3250, "to": 3500}},
            {"text": "一", "offsets": {"from": 3500, "to": 3750}},
            {"text": "起", "offsets": {"from": 3750, "to": 4000}},
            {"text": "看", "offsets": {"from": 4000, "to": 4250}},
            {"text": "看", "offsets": {"from": 4250, "to": 4500}},
            {"text": "1/2", "offsets": {"from": 4500, "to": 5100}},
            {"text": "怎", "offsets": {"from": 5100, "to": 5350}},
            {"text": "麼", "offsets": {"from": 5350, "to": 5550}},
            {"text": "加", "offsets": {"from": 5550, "to": 5800}},
        ]},
    ]
}
parsed = tts.parse_whisper_json(fake_whisper)
aligned = tts.align_to_reference(parsed, g_clean, total_dur=6.0)
check("gemini align: [[sub]] mark lands on 我們", tts.mark_times(g_clean, g_marks, aligned), {"sub": 3.0})
g_cues = tts.respell(tts.caption_cues(g_clean, aligned), g_shown, "demo")
check("gemini align: captions & respell", g_cues, [[0.1, "第一章，分數的加法。"], [3.0, "我們一起看看 1/2 怎麼加。"]])

# engine.py: when run from an external project (e.g. via a symlinked Skill), resolve this checkout's local engine/.
eng_spec = importlib.util.spec_from_file_location("engine", ROOT / ".claude/skills/papermorph/scripts/engine.py")
eng = importlib.util.module_from_spec(eng_spec)
eng_spec.loader.exec_module(eng)
import os as _os, tempfile as _tempfile
_old_cwd = _os.getcwd()
try:
    with _tempfile.TemporaryDirectory() as _tmp:
        _os.chdir(_tmp)
        check("engine.py resolves local engine/ from external cwd", eng.source(None, Path(_tmp) / "site/book"), ROOT / "engine")
finally:
    _os.chdir(_old_cwd)

if failures:
    print("\n".join(failures))
    sys.exit(1)
print("tts text rules: ok")
