"""公開API（/api/videos, /api/songs, /api/random, /playlists）のレスポンス契約テスト。

フロントエンドが実際に使うリクエストとJSON形を固定する。
"""
import datetime as dt
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase

from video.models import Channel, Playlist, PlaylistItem, Song, Video

JST = ZoneInfo('Asia/Tokyo')
THUMB = 'https://inuinouta.s3.ap-northeast-1.amazonaws.com/images/thumbs/'


def video_json(video_id, day, **overrides):
    data = {
        'id': video_id,
        'title': f'title-{video_id}',
        'url': f'https://www.youtube.com/watch?v={video_id}',
        'thumbnail_path': f'{THUMB}{video_id}.jpg',
        'is_open': True,
        'is_member_only': False,
        'is_stream': True,
        'unplayable': False,
        'published_at': f'2024-01-{day:02d}T12:00:00+09:00',
    }
    data.update(overrides)
    return data


class ApiContractTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        with patch('video.services.sync_thumbnail'):
            channel = Channel.objects.create(name='ch', url='https://www.youtube.com/@ch')

            def make_video(video_id, day, **kwargs):
                return Video.objects.create(
                    id=video_id,
                    channel=channel,
                    title=f'title-{video_id}',
                    url=f'https://www.youtube.com/watch?v={video_id}',
                    published_at=dt.datetime(2024, 1, day, 12, 0, tzinfo=JST),
                    **kwargs,
                )

            cls.v_old = make_video('old', 1, is_open=True)
            cls.v_new = make_video('new', 2, is_open=True)
            cls.v_closed = make_video('closed', 3, is_open=False)
            cls.v_member = make_video('member', 4, is_open=True, is_member_only=True)

        def make_song(video, title, start_at):
            return Song.objects.create(
                video=video, title=title, artist='artist', is_original=False,
                start_at=start_at, end_at=start_at + 10,
            )

        cls.s_old = make_song(cls.v_old, 'song-old', 0)
        cls.s_new1 = make_song(cls.v_new, 'song-new1', 0)
        cls.s_new2 = make_song(cls.v_new, 'song-new2', 100)
        cls.s_closed = make_song(cls.v_closed, 'song-closed', 0)
        cls.s_member = make_song(cls.v_member, 'song-member', 0)

    @staticmethod
    def song_json(song, video_data):
        return {
            'video': video_data,
            'id': song.id,
            'title': song.title,
            'artist': 'artist',
            'is_original': False,
            'start_at': song.start_at,
            'end_at': song.end_at,
        }


class SongsApiTest(ApiContractTestCase):
    def test_list_shape_and_public_filter(self):
        res = self.client.get('/api/songs/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(list(body.keys()), ['songs'])  # per_page なしは meta なし
        self.assertEqual(
            [s['id'] for s in body['songs']],
            [self.s_old.id, self.s_new1.id, self.s_new2.id],
        )
        self.assertEqual(
            body['songs'][0],
            self.song_json(self.s_old, video_json('old', 1)),
        )

    def test_recent_request_used_by_front(self):
        res = self.client.get('/api/songs/', {'page': 1, 'per_page': 2, 'sort[]': '-video.published_at'})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual([s['id'] for s in body['songs']], [self.s_new1.id, self.s_new2.id])
        self.assertEqual(body['meta'], {'page': 1, 'per_page': 2, 'total_results': 3, 'total_pages': 2})

    def test_pagination_second_page(self):
        res = self.client.get('/api/songs/', {'page': 2, 'per_page': 2, 'sort[]': '-video.published_at'})
        body = res.json()
        self.assertEqual([s['id'] for s in body['songs']], [self.s_old.id])
        self.assertEqual(body['meta'], {'page': 2, 'per_page': 2, 'total_results': 3, 'total_pages': 2})

    def test_page_out_of_range_is_404(self):
        res = self.client.get('/api/songs/', {'page': 9, 'per_page': 2})
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json(), {'detail': 'Invalid page.'})

    def test_sort_ascending_and_by_own_field(self):
        res = self.client.get('/api/songs/', {'sort[]': 'video.published_at'})
        self.assertEqual(
            [s['id'] for s in res.json()['songs']][0], self.s_old.id,
        )
        res = self.client.get('/api/songs/', {'sort[]': '-id'})
        self.assertEqual(
            [s['id'] for s in res.json()['songs']],
            [self.s_new2.id, self.s_new1.id, self.s_old.id],
        )

    def test_detail(self):
        res = self.client.get(f'/api/songs/{self.s_new1.id}/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json(),
            {'song': self.song_json(self.s_new1, video_json('new', 2))},
        )

    def test_detail_hides_closed_and_member_only(self):
        for song in (self.s_closed, self.s_member):
            self.assertEqual(self.client.get(f'/api/songs/{song.id}/').status_code, 404)

    def test_list_empty(self):
        Song.objects.all().delete()
        res = self.client.get('/api/songs/', {'per_page': 10})
        self.assertEqual(
            res.json(),
            {'songs': [], 'meta': {'page': 1, 'per_page': 10, 'total_results': 0, 'total_pages': 1}},
        )


class VideosApiTest(ApiContractTestCase):
    def test_list_shape_and_public_filter(self):
        res = self.client.get('/api/videos/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(list(body.keys()), ['videos'])
        self.assertEqual(
            body['videos'],
            [
                video_json('new', 2, songs_count=2),
                video_json('old', 1, songs_count=1),
            ],
        )

    def test_pagination(self):
        res = self.client.get('/api/videos/', {'page': 2, 'per_page': 1})
        body = res.json()
        self.assertEqual([v['id'] for v in body['videos']], ['old'])
        self.assertEqual(body['meta'], {'page': 2, 'per_page': 1, 'total_results': 2, 'total_pages': 2})

    def test_detail_embeds_songs(self):
        res = self.client.get('/api/videos/new/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(list(body.keys()), ['video'])
        video = body['video']
        self.assertEqual(
            {k: v for k, v in video.items() if k != 'songs'},
            video_json('new', 2),
        )
        self.assertCountEqual(
            video['songs'],
            [
                {'id': s.id, 'title': s.title, 'artist': 'artist', 'is_original': False,
                 'start_at': s.start_at, 'end_at': s.end_at}
                for s in (self.s_new1, self.s_new2)
            ],
        )

    def test_detail_hides_closed_and_member_only(self):
        for video_id in ('closed', 'member'):
            self.assertEqual(self.client.get(f'/api/videos/{video_id}/').status_code, 404)

    def test_list_empty(self):
        Video.objects.all().delete()
        self.assertEqual(self.client.get('/api/videos/').json(), {'videos': []})


class RandomApiTest(ApiContractTestCase):
    def test_returns_public_songs_with_envelope(self):
        res = self.client.get('/api/random/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(list(body.keys()), ['songs'])
        self.assertCountEqual(
            [s['id'] for s in body['songs']],
            [self.s_old.id, self.s_new1.id, self.s_new2.id],
        )

    def test_per_page_limits_and_meta(self):
        res = self.client.get('/api/random/', {'per_page': 2})
        body = res.json()
        self.assertEqual(len(body['songs']), 2)
        self.assertEqual(body['meta'], {'page': 1, 'per_page': 2, 'total_results': 3, 'total_pages': 2})
        song = body['songs'][0]
        self.assertEqual(
            list(song.keys()),
            ['video', 'id', 'title', 'artist', 'is_original', 'start_at', 'end_at'],
        )
        self.assertEqual(
            list(song['video'].keys()),
            list(video_json('x', 1).keys()),
        )


class PlaylistsApiTest(ApiContractTestCase):
    def test_list_embeds_song_with_video(self):
        playlist = Playlist.objects.create(name='pl', description='d')
        PlaylistItem.objects.create(playlist=playlist, song=self.s_new1, order=0)
        res = self.client.get('/playlists/')
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body), 1)
        self.assertEqual(list(body[0].keys()), ['id', 'name', 'description', 'created_at', 'items'])
        self.assertEqual(
            body[0]['items'],
            [{
                'id': body[0]['items'][0]['id'],
                'order': 0,
                'song': self.song_json(self.s_new1, video_json('new', 2)),
            }],
        )


class SortValidationTest(ApiContractTestCase):
    def test_unknown_sort_field_is_400(self):
        res = self.client.get('/api/songs/', {'sort[]': 'created_at'})
        self.assertEqual(res.status_code, 400)
