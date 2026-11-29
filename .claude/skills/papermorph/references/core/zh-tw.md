# 台灣繁體中文製作指南（zh-TW）

製作台灣繁體中文書籍（課程、繪本、紀錄片、短片、捲動故事或互動地圖）時，依本檔覆蓋預設語系、配音、字型、數學分數排版與用語檢核；其餘共用流程見 [core/publish.md](publish.md)、[core/sound.md](sound.md) 與 [core/engine.md](engine.md)。

## 語系與開書指令

開新書時一律指定 `--lang zh-TW`（支援所有類型：`lesson`、`picture`、`documentary`、`shorts`、`scroll`、`explore`）：

```sh
python3 SKILL/scripts/new_book.py lesson <book> --lang zh-TW
```

`new_book.py` 會自動寫入 `<html lang="zh-TW">`、`CHAPTER.language = 'zh-TW'`、`audio/zh-TW/` 路徑、`content/<book>/chNN/narration.zh-TW.json`，並在 `style.json` 與旁白檔填入台灣腔預設女聲 `zh-TW-HsiaoChenNeural`。

- **引擎語系對應**：`engine.js` 與 `contents.js` 保留既有簡體 `zh`，並對 `zh-TW`、`zh-Hant`、`zh-Hant-TW`、`zh-HK`、`zh-MO`（不分大小寫）自動切換為台灣繁體介面（「隨堂測驗」「空白鍵」「鍵盤快速鍵」「全螢幕」「開啟這本書」等）。
- **範本可見文字**：開書後仍須將模板中的預設英文標題、導言、章節名與題目翻譯為台灣繁體中文（見 [core/publish.md](publish.md#every-book)）。

## 台灣腔語音與語速

- **Edge TTS 台灣單語系聲音**（單語書籍建議選用單語系聲音，避免 `*MultilingualNeural` 逐句誤判腔調，見 [core/sound.md](sound.md#voices)）：

| 語音 ID | 聲線 | 適用情境 |
|---|---|---|
| `zh-TW-HsiaoChenNeural`（預設） | 曉臻（女聲，溫和自然） | 課程講解、教學旁白、老師角色 |
| `zh-TW-YunJheNeural` | 雲哲（男聲，清晰穩定） | 男聲旁白、紀錄片、學生角色 |
| `zh-TW-HsiaoYuNeural` | 曉雨（女聲，輕快活潑） | 繪本角色、輕鬆主題或短片 |

- **預估片長（字數換算）**：台灣中文旁白在 `rate: "-4%"` 下約每秒 3.8–4.4 字（每分鐘約 230–260 字），在 `rate: "+4%"` 的短片節奏下約每秒 4.8–5.5 字；加上每段 `HOLD`（0.6 秒）與每題約 15 秒作答時間，即可在動筆寫稿時估算總分鐘數。
- **BCP-47 檔名與外語字幕**：`tts.py` 與 `eleven.py` 皆支援 `narration.zh-TW.json`（`eleven.py` 會自動傳主語系 `zh` 給 `faster-whisper`）。`tts.py` 比對主語系判定外語字幕，因此台灣中文語音不會被誤標為 `forced`；若書中穿插英文、日文等外語台詞並加上 `"sub"`，仍會自動強制顯示雙語字幕（見 [core/sound.md](sound.md#captions-and-other-languages)）。

## 繁體中文字型與手寫數學風

- **引擎離線預設**：`engine.css` 與 `contents.css` 在 `<html lang="zh-TW">` / `zh-Hant` 下不發外部請求，預設優先採用本機的「霞鶩文楷 TC」（`LXGW WenKai TC`）與「芫荽」（`Iansui`），未安裝時退回系統繁中字型（內文 `"PingFang TC", "Noto Sans TC", "Microsoft JhengHei", sans-serif`；封面與完成頁標題 `"Songti TC", "Noto Serif TC", "PMingLiU", serif`）。按鈕、作答選項與 `<kbd>` 等控制項維持清晰黑體，確保小字與觸控標籤易讀。
- **單本書客製化（`site/<book>/lib/book.css`）**：`engine.py` 同步引擎時會保留各書的 `lib/book.css`。
  - **粉筆手寫數學風**（本機已裝清松手寫體 2 `JasonHandwriting2` 時，讓舞台公式與作答欄呈現手寫數字，符號自動退回數學字型）：

    ```css
    :root {
      --math-font: "JasonHandwriting2", "LXGW WenKai TC", "STIX Two Text", "Cambria Math", serif;
    }
    ```

  - **線上 Web Font 載入**（若該書預設線上閱讀，希望無安裝字型的讀者也能看到霞鶩文楷 TC 或芫荽，可寫在該書自己的 `lib/book.css` 頂端，不放進共用 `engine.css` 以保持引擎離線可用）：

    ```css
    @import url('https://fonts.googleapis.com/css2?family=LXGW+WenKai+TC&family=Iansui&display=swap');
    ```

## 數學分數的顯示與作答

- **行內與舞台分數一律上下排**：寫題目、講解與回饋時，優先用引擎的 `F(n, d)` 與 `$m(F(n, d))` 畫成上下堆疊分數（例如 `[F(1, 2), ' + ', F(1, 4)]`），讓讀者一眼看出分子與分母，避免斜線寫法（如 `24 × 1/4`）在初學階段被誤讀成連除。
- **上下兩格分數作答欄**：`blanks()` 支援 `{ frac: '3/4' }`（選配 `lowest: true`），渲染成「分子／分母」上下兩格數字輸入框與中間分數線：

  ```js
  blanks([
    { parts: [F(1, 2), ' + ', F(1, 4), ' = ', { frac: '3/4' }], why: '通分後相加得到 3/4。' },
    { parts: ['約到最簡：', F(6, 8), ' = ', { frac: '3/4', lowest: true }], why: '分子分母同除以 2。' },
  ])
  ```

  - 正數自動啟用 `inputmode="numeric"`（行動裝置直接開數字鍵盤），並接受全形數字（如 `６`/`８`）；鍵盤可用 `Tab`、`ArrowDown`／`ArrowUp`，或在填完分子後按 `Enter` 直接跳至分母。
  - 等值分數（如 `6/8`）預設算對並附上 SVG 上下分數提醒「還可以約分，約到最簡是 3/4」；加上 `lowest: true` 時則要求最簡分數並提示約分。

## 台灣用語、標點與簡體殘留檢核

- **標點習慣**：中文敘述使用全形標點（`，。：；！？`），一般引號用「」、引號內用『』、書名與作品名用《》、破折號用「——」；中文與英文、數字之間原則上加半形空格（例如 `執行 3 次檢查`、`使用 Python 腳本`）。
- **用語原則（詞對詞、先看詞界）**：
  - 常見科技與介面用語：檔案、資料、程式、軟體、硬體、影片、音訊、資訊、螢幕、全螢幕、空白鍵、快速鍵、滑鼠、印表機、連結、線上、行動裝置、最佳化、相容、除錯、拖曳、復原、預設、支援。
  - 「台」優先於「臺」（如台灣、舞台、平台、台詞）。
  - 依語意與詞界判斷，不盲目整檔取代（例如「文件」指書面公文保留、「數據」指統計數值保留；網址、程式碼識別字與逐字引文維持原樣）。
- **自動化簡體與中國用語檢核**：完稿後、交付前執行 `check_zhtw.py`（呼叫本機 OpenCC `s2twp_jieba.json` 與補充詞表，自動略過網址、日文句與 `lib/` 引擎檔）：

  ```sh
  python3 SKILL/scripts/check_zhtw.py site/<book>/ content/<book>/
  ```

  - 只想檢查簡體字殘留（不做詞彙對照）時加上 `--chars-only`；若 OpenCC 設定檔位於自訂路徑，可用 `--config PATH` 指定。
  - 腳本會列出每個命中的檔案、行號、建議詞與前後文，請逐條確認詞界後再修改。
