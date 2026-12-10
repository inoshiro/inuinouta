# AI 管理 API

手元の AI エージェントなどから、非公開・メンバー限定を含むカタログを参照するための API。公開 API とは認証・serializer を分けている。

| メソッド・パス | 必要な権限 | 説明 |
| --- | --- | --- |
| `GET /api/manage/videos/` | `video.view_video` | 動画一覧（`page`、`per_page`: 既定 50・最大 200） |
| `GET /api/manage/videos/{video_id}/` | `video.view_video`, `video.view_song` | 動画詳細（楽曲を含む） |
| `GET /api/manage/songs/{song_id}/` | `video.view_song` | 楽曲詳細 |

認証は `Authorization: Token <token>` ヘッダのみ（Django のログインセッションは使えない）。本番では必ず `https://` で呼ぶ。

```bash
curl -H "Authorization: Token $INUINOUTA_API_TOKEN" https://<host>/api/manage/videos/
```

レート制限は `inuinouta/inuinouta/settings.py` の `REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['manage']`（初期値 `60/min`、ユーザー単位）。カウンタはプロセス内キャッシュに持つため、gunicorn の worker 数や dyno 数に応じて実効上限は緩くなり、再起動でリセットされる。

## 運用手順

本番（Heroku）では各コマンドを `heroku run ... --app inui-no-uta` で実行する。デプロイ後に一度 `python inuinouta/manage.py migrate` が必要。

1. **AI ユーザーの作成**（自動では作成されない）。Django admin でユーザーを追加するか、次を実行する。パスワードは設定せず、`is_staff` / `is_superuser` は付けない。

   ```bash
   python inuinouta/manage.py shell -c "from django.contrib.auth.models import User; u = User(username='ai-agent'); u.set_unusable_password(); u.save()"
   ```

2. **権限の付与**。Django admin のユーザー編集画面で、`view_video`（Can view 動画）と `view_song`（Can view 楽曲）だけを付与する。`delete_*` 権限は与えない。
3. **token の発行**。出力された token は Git 管理外の安全な場所（パスワードマネージャーや環境変数）に保管し、チャット・Issue・ログへ貼らない。

   ```bash
   python inuinouta/manage.py drf_create_token ai-agent
   ```

4. **ローテーション**。`-r` で再発行すると、旧 token は直ちに使えなくなる。

   ```bash
   python inuinouta/manage.py drf_create_token -r ai-agent
   ```

5. **失効**。Django admin の「トークン」から削除する。ユーザーを無効化（`is_active` を外す）しても利用できなくなる。

## 運用上の制約

- DRF 標準の token は **有効期限がなく**、DB に **ハッシュ化せず保存される**。DB のダンプやバックアップは token を含む機密情報として扱う。
- Django admin のトークン一覧には token がそのまま表示される。token の閲覧権限（`authtoken.*`）は管理者以外に与えない。
- 漏洩の疑いがあれば直ちに失効または再発行する。定期ローテーションの間隔は未決定。
- Sentry へは token を送らないように `inuinouta/inuinouta/sentry_scrubbing.py` で除去している。
- 監査用の `CatalogChangeLog` は後続の更新 API で使う。現時点の読み取り API は記録しない。
