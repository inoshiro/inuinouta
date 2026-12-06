# いぬいのうた

にじさんじ所属のバーチャルライバー戌亥とこの歌動画を視聴しやすくするための Web サイト。

戌亥とこさんの歌を楽曲単位でも動画・歌枠単位でも見つけて、気持ちよく聴き続けられるファン向けアプリのバックエンド API。

## 技術スタック

- Django 4.2 / Django REST Framework
- PostgreSQL（本番）/ SQLite（ローカル）
- YouTube Data API / AWS S3
- Heroku（gunicorn）/ Sentry

## セットアップ

Python 3.14 系を使用する（`.python-version`、Dockerfile、CI、Heroku で共通）。
`requirements.txt` の `psycopg2` はソースからビルドするため、C コンパイラと PostgreSQL の開発ヘッダ（Ubuntu では `build-essential` と `libpq-dev`）が必要。

```bash
# 仮想環境の作成と有効化
python3.14 -m venv env
source env/bin/activate

# 依存パッケージのインストール
pip install -r requirements.txt

# ローカル設定
# inuinouta/inuinouta/local_settings.py を作成し、SECRET_KEY や DB 設定を記述する

# マイグレーション
python inuinouta/manage.py migrate

# 開発サーバ起動
python inuinouta/manage.py runserver
```

### 仮想環境の再作成

Python の系列を上げた場合、既存の仮想環境は流用せず作り直す。

```bash
deactivate 2>/dev/null || true
rm -rf env
python3.14 -m venv env
source env/bin/activate
python --version
python -m pip install -r requirements.txt -r requirements_dev.txt
```

`python3.14` が未導入の場合は、[uv](https://docs.astral.sh/uv/) でも作成できる（`uv self update` で uv を最新にしてから実行する）。

```bash
uv venv --python 3.14 --seed env
```

## 開発コマンド

```bash
# 開発サーバ
python inuinouta/manage.py runserver

# テスト実行
python inuinouta/manage.py test

# video app のテストのみ
python inuinouta/manage.py test video

# 管理コマンド: サムネイルダウンロード
python inuinouta/manage.py download_thumbs --all
python inuinouta/manage.py download_thumbs --latest
python inuinouta/manage.py download_thumbs <video_id>

# Django admin
python inuinouta/manage.py createsuperuser
```

## ディレクトリ構成

```
inuinouta/              # Django project root（manage.py がここ）
├── inuinouta/          # project config（settings, urls, wsgi）
├── video/              # 主要 app
│   ├── models.py       # Channel, Video, Song, Playlist, PlaylistItem
│   ├── serializers.py  # DRF serializers
│   ├── apis.py         # ReadOnly API ViewSet
│   ├── views.py        # テンプレート view + PlaylistViewSet
│   ├── urls.py         # app 内ルーティング
│   ├── utils.py        # 外部 I/O ヘルパー（S3, YouTube）
│   ├── admin.py        # Django admin 設定
│   ├── tests.py        # テスト（整備中）
│   └── management/commands/
│       └── download_thumbs.py
├── templates/
└── static/
```

## API エンドポイント

| パス | ViewSet | 説明 |
| --- | --- | --- |
| `/api/videos/` | `VideoViewSet` (ReadOnly) | 動画一覧・詳細 |
| `/api/songs/` | `SongViewSet` (ReadOnly) | 楽曲一覧・詳細 |
| `/api/random/` | `RandomViewSet` (ReadOnly) | ランダム楽曲 |
| `/api/playlists/` | `PlaylistViewSet` (CRUD) | プレイリスト管理 |
| `/api/manage/` | `video/manage_apis.py` (認証必須・読み取り) | AI 管理 API |

## AI 管理 API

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

### 運用手順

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

### 運用上の制約

- DRF 標準の token は **有効期限がなく**、DB に **ハッシュ化せず保存される**。DB のダンプやバックアップは token を含む機密情報として扱う。
- Django admin のトークン一覧には token がそのまま表示される。token の閲覧権限（`authtoken.*`）は管理者以外に与えない。
- 漏洩の疑いがあれば直ちに失効または再発行する。定期ローテーションの間隔は未決定。
- Sentry へは token を送らないように `inuinouta/inuinouta/sentry_scrubbing.py` で除去している。
- 監査用の `CatalogChangeLog` は後続の更新 API で使う。現時点の読み取り API は記録しない。

## AI 協働ルール

AI エージェント（Copilot / Codex）と協働する際は、以下を参照してください:

- **AGENTS.md** — エージェントの役割分担と基本方針
- **.github/copilot-instructions.md** — 常時読む横断ルール
- **.github/instructions/** — ファイル種別ごとの詳細ルール
  - `architecture.instructions.md` — 責務分離の指針
  - `api.instructions.md` — API 実装の方針
  - `testing.instructions.md` — テストの方針と実行方法

## デプロイ

Heroku へデプロイ。`Procfile` で gunicorn を起動する。

```
web: gunicorn --chdir inuinouta inuinouta.wsgi --log-file -
```
