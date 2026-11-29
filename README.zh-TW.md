<p align="center">
  <a href="https://papermorph.diamonddoge.org/">
    <img src="img/readme/bookshelf.webp" alt="Papermorph 書架：課程、繪本、紀錄片與互動頁" width="420">
  </a>
</p>

<p align="center">
  <strong>Papermorph.TW — <a href="https://github.com/DozenTwelve/Papermorph">DozenTwelve/Papermorph</a> 的台灣繁體中文（<code>zh-TW</code>）分叉版。</strong><br>
  將教科書 PDF、故事或主題觀點，製作成有配音、有動畫、可互動的純靜態網頁書：互動課程、紙偶繪本、紀錄片、直式短片、捲動故事與互動歷史地圖。
</p>

<p align="center">
  <a href="README.md">English README</a>
  ·
  <a href="GUIDE.zh-TW.md">詳細使用手冊</a>
  ·
  <a href=".claude/skills/papermorph/SKILL.md">Skill 說明</a>
  ·
  <a href=".claude/skills/papermorph/references/core/zh-tw.md">台灣繁體中文製作指南</a>
</p>

所有成品皆為純靜態網頁（HTML / JS / CSS / MP3），不需要後端伺服器、資料庫或帳號，整份資料夾可直接部署到任何靜態託管平台。

## 台灣繁體中文化特色（相對於上游）

本分叉保留上游英文架構與既有簡體 `zh` 相容性，並補齊台灣繁體中文原生支援：

- **原生 `zh-TW` 播放器與目錄介面**：`engine.js` 與 `contents.js` 支援完整 BCP-47 語系解析，`zh-TW`、`zh-Hant`、`zh-Hant-TW` 皆自動顯示台灣繁體介面（「隨堂測驗」「空白鍵」「鍵盤快速鍵」「全螢幕」「開啟這本書」等）。
- **離線安全繁中楷書／手寫字型棧**：內文與標題優先採用「霞鶩文楷 TC」（`LXGW WenKai TC`）與「芫荽」（`Iansui`），未安裝時優雅退回系統繁中字型；按鈕與控制項維持清晰黑體，並可於單本書 `lib/book.css` 覆寫手寫數學字型（如清松手寫體 2）。
- **上下兩格分數作答欄**：`blanks()` 新增 `{ frac: '3/4' }`（選配 `lowest: true`），提供分子／分母上下兩格數字輸入、鍵盤跳格、全形數字辨識、等值分數判斷與未約分提醒。
- **台灣腔語音、Gemini TTS 與 BCP-47 工具鏈**：`new_book.py --lang zh-TW` 預設配音為 Edge TTS 台灣女聲 `zh-TW-HsiaoChenNeural`（另支援男聲 `zh-TW-YunJheNeural` 與輕快女聲 `zh-TW-HsiaoYuNeural`）；`tts.py` 亦原生支援 `"engine": "gemini"`（提供不綁專案的 `tw-female`／`tw-male`／`tw-bright` 預設、本機 `~/.config/papermorph/voices.json` 別名覆寫與 Metal `whisper-cli` 對齊）；`lint.py`、`tts.py` 與 `eleven.py` 全支援 `zh-TW` 語系碼與檔名，不誤判外語字幕。
- **外部專案 symlink 掛載相容**：外部專案以符號連結掛載 `.claude/skills/papermorph` 時，`engine.py` 自動解析本機 `Papermorph.TW/engine/`，不誤拉上游快取。
- **Skill 覆蓋層與簡體殘留檢核**：新增 [references/core/zh-tw.md](.claude/skills/papermorph/references/core/zh-tw.md)（含源泉圓體 TW／霞鶩文楷 TC／清松手寫體 2 範本與線上 `.woff2` 指引）、[GUIDE.zh-TW.md](GUIDE.zh-TW.md) 與 `check_zhtw.py`（呼叫本機 OpenCC `s2twp_jieba.json` 檢查簡體字與中國用語，自動略過網址與日文）。

## 快速開始

### 1. 本機預覽內建範例書

```bash
git clone --depth 1 https://github.com/yelban/Papermorph.TW.git
cd Papermorph.TW
python3 .claude/skills/papermorph/scripts/serve.py 8765 site
# 開啟 http://localhost:8765/
```

### 2. 建立一本台灣繁體中文互動課程

```bash
python3 .claude/skills/papermorph/scripts/new_book.py lesson my-course --lang zh-TW
```

後續依指示執行語音合成、靜態檢查與繁體用語檢核：

```bash
uv run --with edge-tts python3 .claude/skills/papermorph/scripts/tts.py \
  content/my-course/ch01/narration.zh-TW.json site/my-course/ch01/audio/zh-TW
python3 .claude/skills/papermorph/scripts/lint.py site/my-course
python3 .claude/skills/papermorph/scripts/check_zhtw.py site/my-course content/my-course
```

詳細的配音挑選、字型覆寫、分數排版與用語規範見 [references/core/zh-tw.md](.claude/skills/papermorph/references/core/zh-tw.md)。

## 環境需求

- [uv](https://docs.astral.sh/uv/)、`ffmpeg`／`ffprobe`、Node.js（供 `lint.py` 與網站檢查使用）
- Playwright 瀏覽器：`uv run --with playwright playwright install chromium firefox`
- OpenCC（選配，供 `check_zhtw.py` 檢查簡體殘留）：`brew install opencc`
- 免費配音使用 Edge TTS（需網路）或 Kokoro（本機）；進階繪本配音、生成插畫或動態片段可選配 OpenRouter / OpenAI API 金鑰

## 專案結構與開發檢查

- `.claude/skills/papermorph/`：Skill 說明、參考文件（含 `references/core/zh-tw.md`）、腳本工具與各類型模板。
- `engine/`：播放器與繪圖引擎唯一原始檔；修改後須以 `python3 .claude/skills/papermorph/scripts/engine.py site` 同步至 `site/`，勿手改各書 `lib/engine.*`。
- `site/`：靜態範例書（完整保留上游英文與日文範例）。

參與開發前請先閱讀 [AGENTS.md](AGENTS.md)，提交前可執行以下驗證：

```bash
python3 .github/scripts/check_skill.py
python3 .github/scripts/check_tts_text.py
python3 .github/scripts/check_site.py
uv run --with playwright engine/check_i18n.py
python3 .claude/skills/papermorph/scripts/check_zhtw.py --selftest
```

## 授權

[MIT](LICENSE)。內附的 MathJax（`engine/vendor/mathjax`）採 Apache License 2.0；`site/` 下各書圖片、錄音與資料保留各自標示之授權條款。
