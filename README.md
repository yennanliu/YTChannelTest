# YTChannelTest

把有權使用的英文影片做成繁體中文（台灣）字幕的小流程。

## 需要的工具
`python3`、[`uv`](https://docs.astral.sh/uv/)、`ffmpeg`。第一次轉錄會下載 Whisper 模型。

## 流程
```bash
# 1. 從 NASA 官方影像庫下載影片、官方字幕（若有）與來源資訊
python3 scripts/fetch_nasa.py 301_BlackHoles

# 2. 在本機用 Whisper 產生英文字幕（會覆寫 en.srt）
scripts/transcribe.sh 301_BlackHoles

# 3. 在 Claude Code 裡請 Claude 翻譯：
#    「依照 docs/translation-rules.md 翻譯 videos/301_BlackHoles」

# 4. 檢查時間軸、段數與行長
python3 scripts/check_srt.py 301_BlackHoles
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

## 測試
```bash
tests/run.sh          # 單元測試，約 1 秒，網路服務都用假的替代
python3 tests/e2e.py  # 端對端測試：真的下載 NASA 影片並執行 Whisper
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
