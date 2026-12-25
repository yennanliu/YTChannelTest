# YouTube 上傳設定（只需做一次）

1. 到 [Google Cloud Console](https://console.cloud.google.com/) 建立一個專案。
2. 在「API 和服務」→「程式庫」啟用 **YouTube Data API v3**。
3. 設定 OAuth 同意畫面：使用者類型選「外部」，並把要上傳的 Google 帳號加入「測試使用者」。
4. 建立 OAuth 用戶端 ID，應用程式類型選「**電腦版應用程式**」，下載 JSON。
5. 把 JSON 放到 repo 外面：
   ```bash
   mkdir -p ~/.config/ytchanneltest && chmod 700 ~/.config/ytchanneltest
   mv ~/Downloads/client_secret_*.json ~/.config/ytchanneltest/client_secret.json
   chmod 600 ~/.config/ytchanneltest/client_secret.json
   ```

第一次執行上傳時會開啟瀏覽器，請登入並選擇頻道。登入憑證存在 `~/.config/ytchanneltest/token.json`。
`client_secret.json` 和 `token.json` 等同密碼，不要分享，也不要放進 git。

## 注意
- 腳本要求的權限可以管理整個頻道的影片，因為字幕 API 需要這個範圍；腳本本身只會查詢頻道和字幕、上傳影片、新增字幕。
- 同意畫面在「測試」狀態時，登入約 7 天後失效，腳本會請你重新登入。
- 影片一律以私人上傳。檢查完再到 YouTube 工作室手動公開。
- 影片 ID 記在 `videos/<id>/youtube.json`。如果在 YouTube 刪掉影片想重傳，先刪掉這個檔案。
- 如果上傳中途斷線，先到 YouTube 工作室確認有沒有留下影片，再重跑。
- 腳本把影片標為「非兒童專屬」。兒童內容請修改 `selfDeclaredMadeForKids`。
