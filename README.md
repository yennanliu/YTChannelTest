# YTChannelTest

把有權使用的外語影片做成繁體中文（台灣）字幕的小流程。

## 需要的工具
- [`uv`](https://docs.astral.sh/uv/)：管理 Python 和所有套件，不用自己裝 Python 或建虛擬環境
- `ffmpeg`
- [Claude Code](https://claude.com/claude-code)：翻譯用

`uv run` 第一次執行時會依 `uv.lock` 自動安裝套件。第一次轉錄還會另外安裝 Whisper 並下載約 1.6 GB 的模型，需要比較久。

轉錄在 Apple 晶片的 Mac 上用 GPU（mlx-whisper），其他電腦用 CPU（openai-whisper）。超過 80 段字幕的影片會先整理共用譯名，再分段同時翻譯。

套件寫在 `pyproject.toml`：用 `uv add <套件>` 新增，用 `uv lock --upgrade` 更新版本，再把 `uv.lock` 一起提交。

## 用介面操作（最簡單）
```bash
uv run scripts/ui.py
```
瀏覽器會開啟 http://127.0.0.1:8765 ，可以：
- 在上方搜尋列貼上 YouTube 網址，或把影片檔拖進頁面，自動加上繁中字幕
- 從縮圖首頁瀏覽、篩選和搜尋已加入的影片
- 搜尋並新增 NASA 影片，一鍵執行下載 → 轉錄 → 翻譯 → 檢查 → 燒字幕
- 刪除一支或多支影片，原片、字幕和成品一次移到垃圾桶
- 看進度條、預估剩餘時間和工作紀錄，也能取消工作
- 邊看影片邊校對字幕，儲存後立刻看到結果
- 看每支影片的原片、字幕和成品放在哪裡，一鍵開啟或在 Finder 顯示
- 在「設定」頁查看使用的模型、路徑、磁碟用量和工具版本
- 以私人上傳到 YouTube（要先完成 [Google 授權設定](docs/youtube-upload.md)）

只有這台電腦連得到。工作一次跑一個；關掉程式會中斷進行中的工作，並清空工作清單。

## 用指令操作
```bash
# 1. 從 NASA 官方影像庫下載影片、官方字幕（若有）與來源資訊
uv run scripts/fetch_nasa.py 301_BlackHoles

# 2. 在本機用 Whisper 產生原文字幕（會覆寫 source.srt）
uv run --group transcribe scripts/transcribe.py 301_BlackHoles

# 3. 用 Claude Code 翻譯（要先安裝並登入 claude 指令，會使用你的 Claude 額度）
uv run scripts/translate.py 301_BlackHoles

# 4. 檢查時間軸、段數與行長
uv run scripts/check_srt.py 301_BlackHoles
```
在本機看結果：
```bash
# 5. 把繁中字幕燒進畫面，產生 videos/<id>/zh-TW.mp4
uv run scripts/burn_subtitles.py 301_BlackHoles
open videos/301_BlackHoles/zh-TW.mp4
```
校對後再上傳到 YouTube（一律設為私人，上傳的是原影片加上可開關的字幕，不是燒好的版本）：
```bash
# 6. 先預覽會送出的內容，再正式上傳影片和繁中字幕
uv run scripts/upload_youtube.py 301_BlackHoles --dry-run
uv run scripts/upload_youtube.py 301_BlackHoles
```
第一次上傳前要先完成 [Google 授權設定](docs/youtube-upload.md)。標題和說明寫在 `videos/<id>/upload.json`。

影片檔不會進 git，執行步驟 1 就能重新下載。

## 匯入 YouTube 影片或自己的檔案
```bash
# 用自己的檔案（建議）。網址可省略，只用來帶入標題和頻道
uv run scripts/import_video.py --file talk.mp4 --url https://youtu.be/... --rights own --lang en

# 只給網址，用 yt-dlp 下載
uv run scripts/import_video.py --url https://youtu.be/... --rights personal --lang ja
```
指令會印出影片 ID，接著從上面的步驟 2 繼續。

- **下載前請確認權利。** YouTube 服務條款不允許未經 YouTube 和權利人許可的下載，CC BY 影片也一樣。
- `--rights` 必填：`own`（自己的）、`permission`（已取得授權）、`cc-by`、`public-domain`、`personal`（只供自己觀看，不能上傳）。
- 匯入的影片和字幕只留在這台電腦，不會進 git。
- `yt-dlp` 免費，不需要帳號。YouTube 改版後可能失效，更新方式：`uv lock --upgrade-package yt-dlp`。電腦上要有 `node` 或 `deno`。

## 測試
```bash
tests/run.sh          # 單元測試，約 1 秒，網路服務都用假的替代
uv run tests/e2e.py   # 端對端測試：真的下載 NASA 影片並執行 Whisper
```
端對端測試不含兩件事：翻譯用測試文字代替，YouTube 上傳只做 `--dry-run`。

每次推到 `main` 或開 PR，GitHub Actions 會自動跑這兩種測試。

## 目前的影片
| ID | 標題 | 狀態 |
|---|---|---|
| [`301_BlackHoles`](videos/301_BlackHoles) | [NASA ScienceCasts: Shedding Light on Black Holes](https://images.nasa.gov/details/301_BlackHoles) | 已翻譯（Claude Opus 5.6），待人工校對 |
| [`248_SpaceGardening`](videos/248_SpaceGardening) | [ScienceCasts: Space Gardening](https://images.nasa.gov/details/248_SpaceGardening) | 已翻譯（Claude Opus 5.6），待人工校對 |
| [`297_ISS-Cement`](videos/297_ISS-Cement) | [NASA ScienceCasts: Cementing Our Place in Space](https://images.nasa.gov/details/297_ISS-Cement) | 已翻譯（Claude Opus 5.6），待人工校對 |
| [`317_VisionChangesInSpace`](videos/317_VisionChangesInSpace) | [NASA ScienceCasts: Vision Changes in Space](https://images.nasa.gov/details/317_VisionChangesInSpace) | 已翻譯（Claude Opus 5.6），待人工校對 |

## 使用素材前
- 只用自己的、已取得授權的、CC BY 或公眾領域的影片。
- NASA 素材須標示 NASA 為來源，不可暗示 NASA 背書，也不可使用 NASA 標誌。影片中若有第三方素材（例如配樂），要另外確認權利。詳見 [NASA 使用規範](https://www.nasa.gov/nasa-brand-center/images-and-media/)。
- 只加翻譯字幕的影片，可能不符合 [YouTube 營利政策](https://support.google.com/youtube/answer/1311392)的「重複使用的內容」規定。
