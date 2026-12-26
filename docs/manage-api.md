# AI 管理 API

手元の AI エージェントなどから、非公開・メンバー限定を含むカタログを参照・編集するための API。公開 API とは認証・serializer を分けている。

| メソッド・パス | 必要な権限 | 説明 |
| --- | --- | --- |
| `GET /api/manage/videos/` | `video.view_video` | 動画一覧（`page`、`per_page`: 既定 50・最大 200） |
| `GET /api/manage/videos/{video_id}/` | `video.view_video`, `video.view_song` | 動画詳細（楽曲を含む） |
| `GET /api/manage/songs/{song_id}/` | `video.view_song` | 楽曲詳細 |
| `PATCH /api/manage/videos/{video_id}/` | `video.change_video` | 動画の部分更新 |
| `POST /api/manage/videos/{video_id}/songs/` | `video.add_song` | 楽曲の作成 |
| `PATCH /api/manage/songs/{song_id}/` | `video.change_song` | 楽曲の部分更新 |
| `POST /api/manage/videos/{video_id}/song-imports/` | `video.add_song` | 楽曲の一括登録（dry-run あり） |

削除、動画の作成、楽曲の一括登録以外の複数件操作はない。

認証は `Authorization: Token <token>` ヘッダのみ（Django のログインセッションは使えない）。本番では必ず `https://` で呼ぶ。

```bash
curl -H "Authorization: Token $INUINOUTA_API_TOKEN" https://<host>/api/manage/videos/
```

## 書き込み

body は JSON（`Content-Type: application/json`）で、次の項目だけを指定できる。ほかの項目が含まれると `400` になる。

| 対象 | 指定できる項目 |
| --- | --- |
| 動画 | `title`, `is_open`, `is_member_only`, `is_stream`, `unplayable`, `published_at` |
| 楽曲 | `title`（作成時は必須）, `artist`, `is_original`, `start_at`, `end_at`（秒、0 以上） |

- **PATCH** は直前に取得した `updated_at` を `expected_updated_at` に指定する。その後に更新されていると `409` になるので、取得し直す。成功すると新しい `updated_at` が返る。
- **POST** は `Idempotency-Key` ヘッダ（1〜128 文字、UUID など）が必須。作成は `201`。通信失敗時は同じキー・同じ内容で再送すると、重複作成せず既存の楽曲（現在の値）が `200` で返る。同じキーを別の内容に使った場合と、作成した楽曲が削除済みの場合は `409`。キーはユーザーと動画の組ごとに区別し、期限はない。
- 成功した作成・更新は、変更前後とともに `CatalogChangeLog` に記録する。

```bash
curl -X POST -H "Authorization: Token $INUINOUTA_API_TOKEN" \
  -H "Content-Type: application/json" -H "Idempotency-Key: $(uuidgen)" \
  -d '{"title": "曲名", "artist": "アーティスト", "start_at": 120}' \
  https://<host>/api/manage/videos/<video_id>/songs/
```

## 楽曲の一括登録

既存の動画へ楽曲を追加する。既存の楽曲の更新・置換・削除はせず、曲名などが一致する楽曲があっても追加する。修正は楽曲の PATCH を使う。

```json
{
  "dry_run": true,
  "songs": [
    {"title": "曲名", "artist": "アーティスト", "is_original": false, "start_at": 346, "end_at": 0}
  ]
}
```

- `dry_run`（必須）と `songs`（1〜200 件）だけを指定できる。各行の項目と制約は楽曲の作成と同じ。
- `dry_run: true` は何も保存・記録せず、`200` で `video_id`, `count`, `songs`（省略した項目を既定値で補った値）を返す。`Idempotency-Key` は不要。
- `dry_run: false` は `Idempotency-Key` ヘッダが必須。全行を 1 トランザクションで作成し、`201` で `video_id`, `count`, `song_ids`（入力順）を返す。
- 行に不正があると、dry-run / 登録とも 1 件も作成せず `400` になる。`row` は 1 始まりの行番号。

  ```json
  {"songs": [{"row": 2, "field": "title", "messages": ["この項目は必須です。"]}]}
  ```

- 同じキー・同じ内容の再送は、何も作成せず最初の `song_ids` を `200` で返す（その後に削除・編集された楽曲の ID もそのまま含む）。同じキーを別の内容（順序の違いを含む）に使うと `409`。キーはユーザーと動画の組ごとに区別し、期限はない。楽曲の作成のキーとは別に扱う。
- 成功した登録は、1 回分を 1 件の `CatalogChangeLog`（操作「一括登録」、`after` に作成した ID と入力内容）として記録する。

apply の前に、同じ body を `dry_run: true` で送って内容を確認する。

## 共通の制限

レート制限は `inuinouta/inuinouta/settings.py` の `REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['manage']`（初期値 `60/min`、ユーザー単位）。カウンタはプロセス内キャッシュに持つため、gunicorn の worker 数や dyno 数に応じて実効上限は緩くなり、再起動でリセットされる。

## 運用手順

本番（Heroku）では各コマンドを `heroku run ... --app inui-no-uta` で実行する。デプロイ後に一度 `python inuinouta/manage.py migrate` が必要。

1. **AI ユーザーの作成**（自動では作成されない）。Django admin でユーザーを追加するか、次を実行する。パスワードは設定せず、`is_staff` / `is_superuser` は付けない。

   ```bash
   python inuinouta/manage.py shell -c "from django.contrib.auth.models import User; u = User(username='ai-agent'); u.set_unusable_password(); u.save()"
   ```

2. **権限の付与**。Django admin のユーザー編集画面で、参照には `view_video`（Can view 動画）と `view_song`（Can view 楽曲）を付与する。編集も任せる場合は `change_video`, `add_song`, `change_song` を追加する。`delete_*` 権限は与えない。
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
- `CatalogChangeLog` に残るのは書き込み API の成功した変更だけで、参照と Django admin での編集は記録しない。冪等性キーの記録を兼ねるため、削除すると同じキーの再送で重複作成される。
