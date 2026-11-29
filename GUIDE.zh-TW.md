# Papermorph.TW 詳細使用手冊

本手冊說明如何使用 **Papermorph.TW**（[DozenTwelve/Papermorph](https://github.com/DozenTwelve/Papermorph) 的台灣繁體中文分叉版）建立、配音、美化、檢核與部署純靜態互動網頁書。

> 給 AI 代理人的開發與改檔規範見 [AGENTS.md](AGENTS.md)；Skill 內部的台灣規則摘要見 [references/core/zh-tw.md](.claude/skills/papermorph/references/core/zh-tw.md)。

## 目錄

1. [一、Papermorph.TW 新增功能總覽](#一papermorphtw-新增功能總覽)
2. [二、環境安裝與前置準備](#二環境安裝與前置準備)
3. [三、兩種掛載方式（本倉使用 vs 外部專案 symlink）](#三兩種掛載方式本倉使用-vs-外部專案-symlink)
4. [四、完整製作流程（從開書到交付）](#四完整製作流程從開書到交付)
   - [步驟 1：開新書](#步驟-1開新書)
   - [步驟 2：撰寫旁白稿（`narration.zh-TW.json`）](#步驟-2撰寫旁白稿narrationzh-twjson)
   - [步驟 3：選擇語音引擎與四層音色配置（Edge / Gemini / Kokoro / ElevenLabs）](#步驟-3選擇語音引擎與四層音色配置edge--gemini--kokoro--elevenlabs)
   - [步驟 4：撰寫動畫與數學上下分數題（`{ frac: '3/4' }`）](#步驟-4撰寫動畫與數學上下分數題-frac-34-)
   - [步驟 5：單書字型客製化與線上部署（`.woff2` / Google Fonts）](#步驟-5單書字型客製化與線上部署woff2--google-fonts)
   - [步驟 6：檢核、預覽、截圖與匯出影片](#步驟-6檢核預覽截圖與匯出影片)
5. [五、倉庫維護、追上游與 CI 驗證](#五倉庫維護追上游與-ci-驗證)
6. [六、常見問題排除（FAQ）](#六常見問題排除faq)

---

## 一、Papermorph.TW 新增功能總覽

本分叉完整保留上游英文架構、既有簡體 `zh` 與日文範例書（`site/meiji/`），並補強以下台灣繁體中文能力：

| 項目 | 說明 | 對應檔案 |
|---|---|---|
| 原生 `zh-TW` 播放器介面 | 支援完整 BCP-47 語系解析，`zh-TW`、`zh-Hant`、`zh-Hant-TW`、`zh-HK`、`zh-MO` 皆顯示台灣繁中介面（「隨堂測驗」「空白鍵」「鍵盤快速鍵」「全螢幕」「開啟這本書」等） | `engine/engine.js`、`engine/contents.js` |
| 離線繁中楷書／手寫字型棧 | 不發外部請求；內文與標題優先「霞鶩文楷 TC」「芫荽」，退回系統繁中字型；按鈕與控制項維持清晰黑體 | `engine/engine.css`、`engine/contents.css` |
| 上下兩格分數作答欄 | `blanks()` 新增 `{ frac: '3/4' }`（選配 `lowest: true`），支援行動裝置數字鍵盤、全形數字、上下跳格、等值判斷與未約分提醒 | `engine/engine.js`、`engine/engine.css` |
| 台灣腔 BCP-47 工具鏈 | `new_book.py --lang zh-TW` 預設 `zh-TW-HsiaoChenNeural`；`lint.py`、`tts.py`、`eleven.py` 全支援 `zh-TW` 語系碼與檔名，不誤判外語字幕 | `scripts/new_book.py`、`lint.py`、`tts.py`、`eleven.py` |
| Gemini TTS 引擎＋本機對齊 | `tts.py` 新增 `"engine": "gemini"`，支援 `gemini-api` CLI 與 HTTPS API、不綁專案的 `tw-female`/`tw-male`/`tw-bright` 預設、本機 `~/.config/papermorph/voices.json` 別名覆寫，以及本機 Metal `whisper-cli` + OpenCC 精準對齊 | `scripts/tts.py` |
| 簡體與中國用語殘留檢核 | 呼叫本機 OpenCC（`s2twp_jieba.json`）與補充詞表掃描簡體字與大陸用語，自動略過網址、日文句與 `lib/` 引擎檔 | `scripts/check_zhtw.py` |
| 外部專案 symlink 相容 | 外部專案以符號連結掛載 `.claude/skills/papermorph` 時，`engine.py` 自動解析本機 `Papermorph.TW/engine/`，不誤拉上游快取 | `scripts/engine.py` |

---

## 二、環境安裝與前置準備

### 1. 基本工具（所有書籍必備）

- **Python 3.10+** 與 **[uv](https://docs.astral.sh/uv/)**
- **ffmpeg / ffprobe**（音訊轉檔、時長讀取、影片匯出）：`brew install ffmpeg`
- **Node.js**（供 `lint.py` 與 `check_site.py` 檢查 JS 語法）
- **Playwright 瀏覽器**（供 `check.py`、`shot.py`、`export.py`、`check_i18n.py` 使用）：

```bash
uv run --with playwright playwright install chromium firefox
```

### 2. 繁體中文與 Gemini TTS 強化工具（建議安裝）

- **OpenCC**（供 `check_zhtw.py` 簡體殘留檢核，以及 Gemini TTS 對齊時簡轉繁）：

```bash
brew install opencc
```

- **whisper.cpp（本機 Metal 語音對齊）**（供 Gemini TTS 產出精準 `[[mark]]` 與字幕時間戳）：

```bash
brew install whisper-cpp
```

下載 ggml 模型（例如 `ggml-large-v3-turbo.bin` 或 `ggml-medium-q5_0.bin`）放進 `~/models/`（`tts.py` 會依序尋找 `WHISPER_MODEL` 環境變數、`~/models/plamo/ggml-large-v3-turbo.bin`、`~/models/ggml-large-v3-turbo.bin`、`~/models/ggml-medium-q5_0.bin`、`~/models/ggml-small.bin`、`~/models/ggml-base.bin`）。

- **Gemini API 憑證**（僅使用 `"engine": "gemini"` 時需要）：
  - 若已安裝 `gemini-api` CLI（例如 `~/.local/bin/gemini-api` 或在 `PATH` 中），`tts.py` 會優先呼叫 `gemini-api tts`；
  - 金鑰會依序自動讀取：
    1. 環境變數 `GEMINI_API_KEY` 或 `GOOGLE_API_KEY`
    2. 旁白檔與目前目錄向上 6 層的 `.env`
    3. `~/.config/papermorph/.env`
    4. `~/.config/video-explainer-tw/.env` / `~/.config/video-explainer/.env`
  - 建議把共用金鑰存一份在 `~/.config/papermorph/.env`（格式：`GEMINI_API_KEY=你的金鑰`），跨任何專案目錄都免重複設定。

- **建議安裝於本機的開源繁中字型**（均為 SIL OFL 1.1，裝在 macOS `~/Library/Fonts/`）：
  - `LXGW WenKai TC`（霞鶩文楷 TC）
  - `Iansui`（芫荽）
  - `GenSenRounded2 TW R`（源泉圓體 TW）
  - `JasonHandwriting2`（清松手寫體 2，粉筆數學手寫風）

---

## 三、兩種掛載方式（本倉使用 vs 外部專案 symlink）

### 方式 A：直接在 `Papermorph.TW` 倉庫內製作

```bash
git clone https://github.com/yelban/Papermorph.TW.git
cd Papermorph.TW
```

在 Claude Code / OpenCode 中直接執行 `/papermorph`，或於終端機手動呼叫 `.claude/skills/papermorph/scripts/` 內的腳本。

### 方式 B：在外部專案以符號連結掛載（如 `vv-video`）

若你想在另一個專案目錄裡使用 `Papermorph.TW` 的完整繁中技能與最新引擎，不必複製檔案，建一條符號連結即可：

```bash
cd /path/to/your-project
mkdir -p .claude/skills
ln -s ~/zoo/skills/Papermorph.TW/.claude/skills/papermorph .claude/skills/papermorph
```

透過符號連結呼叫 `new_book.py` 或 `engine.py` 時，`engine.py` 會依以下順序尋找引擎：

1. 外部專案自己若有 `engine/engine.js`（目前目錄或目標書上層）→ 優先使用該專案的引擎；
2. 否則透過 `Path(__file__).resolve().parents` 自動定位到 `~/zoo/skills/Papermorph.TW/engine/` → 直接複製繁中引擎，不會誤拉上游舊版快取；
3. 若獨立安裝且完全沒有本地 `engine/` 資料夾，才退回下載 `DEFAULT` 版本。

---

## 四、完整製作流程（從開書到交付）

### 步驟 1：開新書

在包含 `site/`、`books/`、`content/`、`tools/` 的專案根目錄執行（或用 `--root` 指定其他目錄）：

```bash
python3 .claude/skills/papermorph/scripts/new_book.py lesson my-math --lang zh-TW
```

支援 6 種書籍類型：

| 類型 | 指令範例 | 適用場景 |
|---|---|---|
| `lesson` | `new_book.py lesson my-math --lang zh-TW` | 互動教學課程（含章節目錄、隨堂測驗、章末練習） |
| `picture` | `new_book.py picture my-story --lang zh-TW [--painted]` | 紙偶動畫繪本（可搭 `--painted` 使用繪圖清單） |
| `documentary` | `new_book.py documentary my-doc --lang zh-TW [--maps]` | 橫式紀錄片（可搭 `--maps` 加入地圖套件） |
| `shorts` | `new_book.py shorts my-short --lang zh-TW [--maps]` | 9:16 直式短片（3 分鐘內重點解說） |
| `scroll` | `new_book.py scroll my-scroll --lang zh-TW` | 捲動式圖文故事（無播放器引擎） |
| `explore` | `new_book.py explore my-map --lang zh-TW` | 可探索歷史互動地圖（無播放器引擎） |

常用旗標：
- `--lang zh-TW`：自動寫入 `<html lang="zh-TW">`、`CHAPTER.language = 'zh-TW'`、`audio/zh-TW/`、`narration.zh-TW.json`，並預填台灣預設語音 `zh-TW-HsiaoChenNeural`。
- `--chapter N`：指定試作章節編號（預設 `1`，產出 `ch01`）。
- `--root DIR`：在指定暫存或外部資料夾建立書本（例如 `--root /tmp/pm-tw-test`）。

開書完成後，請將 `site/<book>/index.html` 與 `site/<book>/ch01/index.html` 中模板預留的英文標題、簡介與章節名稱改為台灣繁體中文。

---

### 步驟 2：撰寫旁白稿（`narration.zh-TW.json`）

檔案位於 `content/<book>/ch01/narration.zh-TW.json`，每個 key 對應 `BEATS` 中的一個 beat id（beat id 與 mark 名稱請保持純 ASCII）：

```json
{
  "engine": "edge",
  "voice": "zh-TW-HsiaoChenNeural",
  "rate": "-4%",
  "beats": {
    "intro": "第一章，分數的加法。[[sub]]我們一起看看 {{1/2|二分之一}} 加上 {{1/4|四分之一}} 要怎麼算。",
    "idea": "先找相同的分母。[[common]]二分之一等於四分之二，[[sum]]加上四分之一，就得到四分之三。",
    "q1": "現在來做一題隨堂測驗，把答案填進上下兩格分數欄裡。"
  }
}
```

#### 旁白語法重點
- **`[[mark]]` 動畫時間標記**：放在動畫要對齊的那個字正前方。網頁腳本呼叫 `m('sub')` 就會回傳該字開講的秒數。調整標記位置後重跑 `tts.py` 會直接命中快取，**不重新合成音檔**。
- **`{{shown|spoken}}` 讀音重拼**：語音唸 `spoken`（如 `二分之一`），畫面字幕顯示 `shown`（如 `1/2`）。快取鍵只看 `spoken`，只改字幕寫法不花額度。
- **多角色對話（`voices`）**：

```json
{
  "engine": "gemini",
  "voice": "tw-female",
  "voices": {
    "teacher": { "voice": "tw-female" },
    "student": { "voice": "tw-male" }
  },
  "beats": {
    "intro": { "speaker": "teacher", "text": "今天來學分數加法。" },
    "ask":   { "speaker": "student", "text": "分母不同也可以直接加嗎？" }
  }
}
```

- **外語台詞強制字幕（`sub`）**：在單一 beat 寫 `{"speaker": "en_char", "text": "Hello!", "sub": "Hello!（你好！）"}`。若該角色語音主語系與 `narration.zh-TW.json` 不同（如 `en-US-*`），`tts.py` 會自動加上 `forced: true` 即使關字幕也顯示；若是 Gemini 音色想手動強制顯示，可加 `"forced": true`。
- **台灣中文片長估算**：`rate: "-4%"` 教學語速約每秒 3.8–4.4 字（每分鐘約 230–260 字）；`rate: "+4%"` 短片語速約每秒 4.8–5.5 字；另加每段 `HOLD`（0.6 秒）與每題約 15 秒作答時間。

---

### 步驟 3：選擇語音引擎與四層音色配置（Edge / Gemini / Kokoro / ElevenLabs）

`Papermorph.TW` 支援 4 層互補配置，可視是否需要 API key、跨人協作或客製聲線自由選用：

#### 引擎總覽

| 引擎 | 設定方式 | 執行指令 | 特色與適用情境 |
|---|---|---|---|
| **Edge TTS**（預設） | `"engine": "edge"`（可省略） | `uv run --with edge-tts python3 $SKILL/scripts/tts.py <json> <out>` | 免費免金鑰、內建 `WordBoundary` 時間戳、速度最快 |
| **Gemini TTS** | `"engine": "gemini"` | `python3 $SKILL/scripts/tts.py <json> <out>` | 演繹感自然、支援 `--style` 與自訂音色；標準庫即可跑，本機 Metal `whisper-cli` 對齊 |
| **Kokoro** | `"engine": "kokoro"` | `uv run --python 3.12 --with kokoro python3 $SKILL/scripts/tts.py <json> <out>` | 本機開源離線模型（以英文為主） |
| **ElevenLabs** | 獨立腳本 `eleven.py` | `uv run --with faster-whisper --with numpy python3 $SKILL/scripts/eleven.py <json> <out>` | 透過 OpenRouter 付費使用高表現力聲線（繪本／紀錄片） |

#### 層級 1：Edge TTS 台灣單語系聲音（免金鑰、開箱即用）

單語書籍建議選用單語系聲音（避免 `*MultilingualNeural` 逐句誤判口音）：
- `zh-TW-HsiaoChenNeural`（曉臻，預設女聲，溫和自然）
- `zh-TW-YunJheNeural`（雲哲，男聲，清晰穩定）
- `zh-TW-HsiaoYuNeural`（曉雨，女聲，輕快活潑）

#### 層級 2：Gemini 通用系統音色預設（不綁專案，任何 `GEMINI_API_KEY` 皆可用）

團隊協作、開源分享或剛拿到新金鑰時，推薦直接使用這 3 組內建 prebuilt 台灣預設：

| `voice` 寫法 | 底層系統音色 | 預設風格 |
|---|---|---|
| `tw-female`（別名 `tw-teacher`、`台灣女聲`、`台灣老師`） | `Kore` | 溫和清晰的台灣腔教學旁白 |
| `tw-male`（別名 `台灣男聲`） | `Charon` | 沉穩清晰的台灣腔男聲旁白 |
| `tw-bright`（別名 `台灣輕快`） | `Aoede` | 輕快親切的台灣腔說書／繪本旁白 |

也可以直接指定其他 Gemini 系統音色（可用 `gemini-api voices list --type '["prebuilt"]'` 查詢）並自寫風格：

```json
{
  "engine": "gemini",
  "model": "gemini-3.8-flash-tts",
  "voice": "Kore",
  "style": "Speak verbatim in Mandarin Chinese (Taiwan). Warm, clear teacher tone, about 4 syllables per second."
}
```

#### 層級 3：專案客製音色（`voice_<id>`）與本機自訂別名設定（`voices.json`）

透過 `gemini-api voices create --prompt "<音色描述>"` 建立的客製音色（`voice_<id>`）屬於該次呼叫所使用的 GCP 專案（換別的專案金鑰會回傳 `404`）。

- `tts.py` 內建 `vv-video` 兩組角色別名：`riho`（別名 `voice_riho`、`太田梨步` → `voice_3b5y9u7904gp`）與 `yusuke`（別名 `voice_yusuke`、`乃木憂助` → `voice_qee9zsjjeh6d`）。
- 若要**跨專案把自己的金鑰統一套用**：將對應專案的 `GEMINI_API_KEY` 放進 `~/.config/papermorph/.env`。
- 若**換新專案／其他人要覆寫別名而不改 repo 內的 `narration.zh-TW.json`**：建立 `~/.config/papermorph/voices.json`（亦可透過 `PAPERMORPH_VOICES=/path/to/voices.json` 指定，並相容 `~/.config/video-explainer-tw/voices.json`）：

```json
{
  "gemini": {
    "riho": {
      "voice": "voice_your_own_id",
      "style": "Speak verbatim in Mandarin Chinese (Taiwan). Calm, clever pace, about 4 syllables per second."
    },
    "host": "Aoede|Warm, lively Taiwan Mandarin host."
  }
}
```

**Gemini 音色解析優先順序**：
`narration JSON 的 style / inline voice|style` → `PAPERMORPH_VOICES` → `~/.config/papermorph/voices.json` → `~/.config/video-explainer-tw/voices.json` → 內建 `GEMINI_PRESETS` → 原字直傳 Gemini API。

---

### 步驟 4：撰寫動畫與數學上下分數題（`{ frac: '3/4' }`）

在 `site/<book>/ch01/index.html` 編寫章節畫面時：

1. **舞台與題幹分數一律上下排**：使用 `F(n, d)` 與 `$m(F(n, d))`（注意 `$m(...)` 接收可變參數，不要多包一層中括號 `[...]`），避免斜線 `24 × 1/4` 造成閱讀誤解。
2. **上下兩格分數作答欄**：在 `blanks()` 裡使用 `{ frac: '3/4' }`（需要求最簡分數時加 `lowest: true`）：

```js
const BEATS = [
  ['idea', '通分相加', (m) => {
    const p = panel(0);
    T(p, '先找相同的分母，再把分子相加', { x: 800, y: 140, size: 34, fill: COL.dim, anchor: 'middle' });
    const e1 = M(p, [F(1, 2), ' + ', F(1, 4)], { x: 800, y: 310, size: 72, o: 0 }); show(e1, .2);
    const e2 = M(p, ['= ', F(2, 4), ' + ', F(1, 4)], { x: 800, y: 480, size: 72, fill: COL.quiz, o: 0 }); show(e2, m('common'));
    const e3 = M(p, ['= ', F(3, 4)], { x: 800, y: 650, size: 76, fill: COL.good, o: 0 }); show(e3, m('sum'));
  }],
  ['q1', '隨堂測驗', () => {
    const p = panel(0);
    M(p, [F(1, 2), ' + ', F(1, 4), ' = ?'], { x: 800, y: 260, size: 68 });
  }, { ask: done => quiz(BAND, [{
    id: 'c-frac',
    prompt: ['算出 ', $m(F(1, 2), ' + ', F(1, 4)), ' 的結果：'],
    build: blanks([{
      parts: [F(1, 2), ' + ', F(1, 4), ' = ', { frac: '3/4' }],
      why: ['通分後 ', $m(F(2, 4), ' + ', F(1, 4), ' = ', F(3, 4)), '。'],
      hint: '先把分母都換成 4，再把分子相加。',
    }]),
  }], done) }],
].map(([id, title, run, extra]) => ({ id, title, run, ...extra }));
```

`{ frac: '3/4' }` 內建互動行為：
- 正數自動設 `inputmode="numeric"`（手機／平板直接跳數字鍵盤），並接受全形數字（如 `６`／`８`）。
- 支援 `Tab`、`ArrowDown`／`ArrowUp` 切換分子與分母；在分子填完、分母仍空時按 `Enter` 會直接跳到分母。
- 填等值未約分分數（如 `6/8`）：預設判「正確」並附 SVG 上下分數提醒「還可以約分，約到最簡是 3/4」；若設 `lowest: true`，則判「還不對」並提示「還可以約分，請約成最簡分數。」。

---

### 步驟 5：單書字型客製化與線上部署（`.woff2` / Google Fonts）

**原則**：絕不手改 `site/<book>/lib/engine.css`；單書風格一律寫在 `site/<book>/lib/book.css`（章節頁）與 `site/<book>/index.html` 的 `<style>`（封面與目錄頁），執行 `engine.py site` 同步引擎時會完整保留 `lib/book.css` 與 `lib/fonts/`。

#### 範本 A：標題「源泉圓體 TW」＋內文與字幕「霞鶩文楷 TC」

貼進 `site/<book>/lib/book.css`：

```css
:root {
  --ui: "LXGW WenKai TC", "Iansui", "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
}
:root .cover-t,
:root .fin .prompt {
  font-family: "GenSenRounded2 TW R", "GenSenRounded2 TW", "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
}
```

#### 範本 B：全書統一「源泉圓體 TW」（含按鈕）

貼進 `site/<book>/lib/book.css`：

```css
:root {
  --ui: "GenSenRounded2 TW R", "GenSenRounded2 TW", "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
  --ui-sans: "GenSenRounded2 TW R", "GenSenRounded2 TW", "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
}
:root .cover-t,
:root .fin .prompt {
  font-family: "GenSenRounded2 TW R", "GenSenRounded2 TW", "PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif;
}
```

#### 範本 C：粉筆手寫數學風（可與上面任一組並用）

```css
:root {
  --math-font: "JasonHandwriting2", "LXGW WenKai TC", "STIX Two Text", "Cambria Math", serif;
}
```

#### 部署到外部網站（如 `learn.auo.to`）載入線上字型

外部讀者的裝置沒有 `~/Library/Fonts/`，請依字型來源選擇其一加在**該書自己的 `lib/book.css` 頂端**：

1. **Google Fonts（霞鶩文楷 TC、芫荽、Noto Sans TC）**——內建 `unicode-range` 分片，開箱即用：

```css
@import url('https://fonts.googleapis.com/css2?family=LXGW+WenKai+TC&family=Iansui&display=swap');
```

2. **自託管子集 `.woff2`（源泉圓體 TW、清松手寫體 2 等 Google Fonts 未收錄字型）**：
   先將該書使用到的字元抽出子集（約 100–400 KB，避免整顆 10+ MB OTF 拖慢載入），放到 `site/<book>/lib/fonts/`：

```bash
# 收集該書文字後抽子集轉 woff2（GenSenRounded2 / JasonHandwriting2 皆為 SIL OFL 1.1）
uv run --with fonttools --with brotli pyftsubset ~/Library/Fonts/GenSenRounded2TW-R.otf \
  --text-file=/tmp/book-chars.txt --flavor=woff2 \
  --output-file=site/<book>/lib/fonts/GenSenRounded2TW-R.woff2
```

在 `site/<book>/lib/book.css` 頂端宣告（同站多書共用可改放 `/fonts/` 共用瀏覽器快取）：

```css
@font-face {
  font-family: "GenSenRounded2 TW R";
  src: url(fonts/GenSenRounded2TW-R.woff2) format("woff2");
  font-weight: 400 700;
  font-style: normal;
  font-display: swap;
}
```

---

### 步驟 6：檢核、預覽、截圖與匯出影片

```bash
# 1. 靜態檢查（JS 語法、全域變數衝突、beat/mark/MP3/音效完整性）
python3 .claude/skills/papermorph/scripts/lint.py site/<book>

# 2. 台灣繁體與簡體殘留檢核（完整詞彙模式；只要查簡體字形加 --chars-only）
python3 .claude/skills/papermorph/scripts/check_zhtw.py site/<book> content/<book>
python3 .claude/skills/papermorph/scripts/check_zhtw.py --chars-only site/<book> content/<book>

# 3. 啟動無快取預覽伺服器（音訊播放需透過 HTTP）
python3 .claude/skills/papermorph/scripts/serve.py 8765 site
# 瀏覽器開啟 http://localhost:8765/<book>/ 與 http://localhost:8765/<book>/ch01/

# 4. 瀏覽器自動化檢查（零錯誤、零缺檔、核對每段片長）
uv run --with playwright python3 .claude/skills/papermorph/scripts/check.py ch01 \
  --url http://localhost:8765/<book>/ --browsers chromium

# 5. 產出分鏡截圖與總覽表（目視檢查版面、字型、分數對齊）
uv run --with playwright --with pillow python3 .claude/skills/papermorph/scripts/shot.py ch01 \
  --url http://localhost:8765/<book>/ --out books/<book>/review/ch01

# 6. 匯出 1080p MP4 與 .srt 字幕（選配 --captions 燒錄畫面字幕）
uv run --with playwright --with numpy python3 .claude/skills/papermorph/scripts/export.py ch01 \
  --url http://localhost:8765/<book>/ --out books/<book>/export
```

交付網站時，只需要發布 `site/<book>/` 資料夾（純靜態檔案）；`books/`、`content/`、`tools/` 保留在本機即可。

---

## 五、倉庫維護、追上游與 CI 驗證

### 修改引擎並同步全站

所有播放器與樣式修改只在 `engine/` 進行，改完一律用 `engine.py` 同步：

```bash
python3 .claude/skills/papermorph/scripts/engine.py site
```

### 同步上游 `DozenTwelve/Papermorph`

```bash
git fetch upstream
git merge upstream/main
python3 .claude/skills/papermorph/scripts/engine.py site
```

> 切勿對日文範例書 `site/meiji/` 執行 OpenCC 或簡繁替換。

### 提交前必跑的完整驗證清單

```bash
# 1. Skill 文件連結、腳本登記、旗標與語法檢查
python3 .github/scripts/check_skill.py

# 2. 全站 22 本書引擎一致性、lint 與 JS 語法檢查
python3 .github/scripts/check_site.py

# 3. 語音文字規則、BCP-47、Gemini TTS 預設／別名／對齊與 engine.py 測試
python3 .github/scripts/check_tts_text.py

# 4. 瀏覽器多語回歸（確認 en / zh / ru / ja / ar 與 zh-TW / zh-Hant-TW、字型、分數欄全過）
uv run --with playwright engine/check_i18n.py

# 5. 繁中檢核工具自測與開書自測
python3 .claude/skills/papermorph/scripts/check_zhtw.py --selftest
python3 .claude/skills/papermorph/scripts/new_book.py --selftest

# 6. Python 靜態檢查（無 pipx 時可用 uvx）
uvx ruff check --select F,E9 --ignore F401 .claude/skills/papermorph/scripts .github engine
```

---

## 六、常見問題排除（FAQ）

1. **Gemini TTS 回傳 `404 not_found`（`The voice was not found`）**
   - `riho`／`yusuke` 等客製 `voice_<id>` 綁定建立該音色的 GCP 專案。三種解法擇一：
     - 將該專案的 `GEMINI_API_KEY` 寫入 `~/.config/papermorph/.env`（或專案 `.env`）；
     - 在 `~/.config/papermorph/voices.json` 把該別名覆寫為自己專案的 `voice_<id>`；
     - 改用不綁專案的系統預設音色：`tw-female`、`tw-male`、`tw-bright`（或 `Kore`、`Charon`、`Aoede`）。
2. **執行 Gemini TTS 時印出 `WARNING whisper-cli ... not found`**
   - 代表本機缺少 `whisper-cli` 或 ggml 模型，此時仍會產出音檔但改用字數比例估算時間戳。安裝 `brew install whisper-cpp` 並將 ggml 模型放進 `~/models/`（或設定 `WHISPER_MODEL`）即可啟用本機 Metal 精準對齊。
3. **執行 `engine.py site` 會覆蓋我寫好的字型或字型檔嗎？**
   - 不會。`engine.py` 只同步共用的 `engine.*`、`contents.*`、`units.*`、`volume.*`、`math.js`，永遠保留各書的 `lib/book.css` 與 `lib/fonts/`。
4. **在本機看得到霞鶩文楷／源泉圓體，部署上網後手機看不到？**
   - 外部裝置未安裝本機字型。請參考 [步驟 5](#步驟-5單書字型客製化與線上部署woff2--google-fonts)，在單書 `lib/book.css` 加上 Google Fonts `@import` 或自託管子集 `.woff2` 的 `@font-face`。
5. **`check_zhtw.py` 列出「文件 -> 檔案」或「查看 -> 檢視」這類提示要全部改嗎？**
   - 不用盲目全換。`check_zhtw.py` 是輔助審閱工具，請看每筆輸出的前後文判斷詞界（例如書面公文保留「文件」、介面「查看全部」依習慣保留）；若只想抓簡體字殘留，可改跑 `check_zhtw.py --chars-only`。
