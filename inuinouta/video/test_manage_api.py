from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase
from rest_framework.throttling import ScopedRateThrottle

from inuinouta.sentry_scrubbing import build_event_scrubber
from video.manage_apis import (
    ManageSongCreateView,
    ManageSongDetailView,
    ManageVideoDetailView,
    ManageVideoListView,
)
from video.models import CatalogChangeLog, Channel, Song, Video

VIDEO_FIELDS = {
    'id', 'channel_id', 'title', 'url', 'is_open', 'is_member_only', 'is_stream',
    'unplayable', 'published_at', 'created_at', 'updated_at', 'songs_count',
}
SONG_FIELDS = {
    'id', 'video_id', 'title', 'artist', 'is_original', 'start_at', 'end_at',
    'created_at', 'updated_at',
}


class ManageApiTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        with patch('video.services.sync_thumbnail'):
            channel = Channel.objects.create(name='ch', url='https://www.youtube.com/@test')

            def make_video(video_id, **flags):
                return Video.objects.create(
                    id=video_id,
                    channel=channel,
                    title=video_id,
                    url=f'https://www.youtube.com/watch?v={video_id}',
                    **flags,
                )

            cls.public = make_video('public01', is_open=True)
            cls.closed = make_video('closed01', is_open=False)
            cls.member = make_video('member01', is_open=True, is_member_only=True)
        cls.late_song = Song.objects.create(video=cls.closed, title='late', start_at=200)
        cls.early_song = Song.objects.create(video=cls.closed, title='early', start_at=10)
        cls.member_song = Song.objects.create(video=cls.member, title='member')

    def setUp(self):
        # Throttle history lives in the process-wide cache.
        ScopedRateThrottle.cache.clear()

    def authenticate(self, *codenames, username='agent'):
        user = User.objects.create_user(username=username)
        user.user_permissions.set(Permission.objects.filter(
            content_type__app_label='video', codename__in=codenames,
        ))
        token = Token.objects.create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        return user

    def urls(self):
        return [
            reverse('manage:video-list'),
            reverse('manage:video-detail', args=[self.closed.id]),
            reverse('manage:song-detail', args=[self.member_song.id]),
        ]


class ManageApiAuthTest(ManageApiTestCase):
    def assert_all(self, status):
        for url in self.urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, status)

    def test_without_token_is_unauthorized(self):
        self.assert_all(401)

    def test_invalid_token_is_unauthorized(self):
        self.client.credentials(HTTP_AUTHORIZATION='Token invalid')
        self.assert_all(401)

    def test_session_login_is_not_accepted(self):
        self.client.force_login(User.objects.create_superuser('admin', password='x'))
        self.assert_all(401)

    def test_inactive_user_token_is_unauthorized(self):
        user = self.authenticate('view_video', 'view_song')
        user.is_active = False
        user.save()
        self.assert_all(401)

    def test_without_permission_is_forbidden(self):
        self.authenticate()
        self.assert_all(403)

    def test_view_video_only(self):
        self.authenticate('view_video')
        list_url, video_url, song_url = self.urls()
        self.assertEqual(self.client.get(list_url).status_code, 200)
        # Video detail embeds songs.
        self.assertEqual(self.client.get(video_url).status_code, 403)
        self.assertEqual(self.client.get(song_url).status_code, 403)

    def test_view_song_only(self):
        self.authenticate('view_song')
        list_url, video_url, song_url = self.urls()
        self.assertEqual(self.client.get(list_url).status_code, 403)
        self.assertEqual(self.client.get(video_url).status_code, 403)
        self.assertEqual(self.client.get(song_url).status_code, 200)

    def test_unsupported_write_methods_are_not_allowed(self):
        self.authenticate(
            'view_video', 'view_song', 'add_video', 'change_video', 'delete_video',
            'add_song', 'change_song', 'delete_song',
        )
        list_url, video_url, song_url = self.urls()
        create_url = reverse('manage:song-create', args=[self.closed.id])
        cases = [
            (list_url, ('post', 'put', 'patch', 'delete')),
            (video_url, ('post', 'put', 'delete')),
            (song_url, ('post', 'put', 'delete')),
            (create_url, ('get', 'put', 'patch', 'delete')),
        ]
        for url, methods in cases:
            for method in methods:
                with self.subTest(url=url, method=method):
                    response = getattr(self.client, method)(url)
                    self.assertEqual(response.status_code, 405)
        self.assertEqual(Video.objects.count(), 3)
        self.assertEqual(Song.objects.count(), 3)


class ManageApiReadTest(ManageApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate('view_video', 'view_song')

    def test_video_list_includes_closed_and_member_only(self):
        body = self.client.get(reverse('manage:video-list')).json()
        self.assertEqual(set(body), {'count', 'next', 'previous', 'results'})
        videos = {v['id']: v for v in body['results']}
        self.assertEqual(set(videos), {'public01', 'closed01', 'member01'})
        self.assertEqual(set(videos['closed01']), VIDEO_FIELDS)
        self.assertEqual(videos['closed01']['songs_count'], 2)
        self.assertEqual(videos['public01']['songs_count'], 0)
        self.assertIsNotNone(videos['closed01']['updated_at'])

    def test_video_list_pagination(self):
        body = self.client.get(reverse('manage:video-list'), {'per_page': 2}).json()
        self.assertEqual(body['count'], 3)
        self.assertEqual(len(body['results']), 2)
        self.assertIsNotNone(body['next'])

    def test_video_detail(self):
        url = reverse('manage:video-detail', args=[self.closed.id])
        body = self.client.get(url).json()
        self.assertEqual(set(body), VIDEO_FIELDS | {'songs'})
        self.assertEqual([s['title'] for s in body['songs']], ['early', 'late'])
        self.assertEqual(set(body['songs'][0]), SONG_FIELDS)
        self.assertIsNotNone(body['updated_at'])

    def test_song_detail(self):
        url = reverse('manage:song-detail', args=[self.member_song.id])
        body = self.client.get(url).json()
        self.assertEqual(set(body), SONG_FIELDS)
        self.assertEqual(body['video_id'], self.member.id)
        self.assertIsNotNone(body['updated_at'])

    def test_non_standard_video_url_does_not_break(self):
        Video.objects.filter(pk=self.closed.pk).update(url='https://youtu.be/closed01')
        for url in self.urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_unknown_id_returns_404(self):
        for name, arg in (('manage:video-detail', 'missing'), ('manage:song-detail', 999999)):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name, args=[arg])).status_code, 404)

    def test_read_does_not_create_change_log(self):
        for url in self.urls():
            self.client.get(url)
        self.assertFalse(CatalogChangeLog.objects.exists())


class PublicApiRegressionTest(ManageApiTestCase):
    def test_public_api_stays_anonymous_and_filtered(self):
        videos = self.client.get('/api/videos/').json()['videos']
        self.assertEqual([v['id'] for v in videos], [self.public.id])
        self.assertNotIn('updated_at', videos[0])
        self.assertEqual(self.client.get('/api/songs/').json(), {'songs': []})
        self.assertEqual(self.client.get(f'/api/videos/{self.closed.id}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/songs/{self.member_song.id}/').status_code, 404)

    def test_public_api_does_not_read_manage_tokens(self):
        self.client.credentials(HTTP_AUTHORIZATION='Token invalid')
        self.assertEqual(self.client.get('/api/videos/').status_code, 200)


class ManageApiThrottleTest(ManageApiTestCase):
    def test_every_manage_view_uses_the_manage_scope(self):
        views = (
            ManageVideoListView, ManageVideoDetailView,
            ManageSongDetailView, ManageSongCreateView,
        )
        for view in views:
            with self.subTest(view=view.__name__):
                self.assertEqual(view.throttle_classes, [ScopedRateThrottle])
                self.assertEqual(view.throttle_scope, 'manage')
        self.assertIn('manage', ScopedRateThrottle.THROTTLE_RATES)

    def test_exceeding_the_rate_returns_429_only_on_manage_api(self):
        self.authenticate('view_video', 'view_song')
        url = reverse('manage:video-list')
        with patch.object(ScopedRateThrottle, 'THROTTLE_RATES', {'manage': '2/min'}):
            statuses = [self.client.get(url).status_code for _ in range(3)]
            self.assertEqual(statuses, [200, 200, 429])
            self.assertEqual(self.client.get('/api/videos/').status_code, 200)


class SentryScrubbingTest(SimpleTestCase):
    def test_token_is_removed_from_headers_and_local_variables(self):
        secret = 'not-a-real-token-0123456789'
        local_vars = {
            'key': secret,
            'environ': {'HTTP_AUTHORIZATION': f'Token {secret}'},
        }
        event = {
            'request': {'headers': {'Authorization': f'Token {secret}'}},
            'exception': {'values': [{'stacktrace': {'frames': [{'vars': local_vars}]}}]},
        }

        build_event_scrubber().scrub_event(event)

        self.assertNotIn(secret, repr([event['request'], local_vars['environ']]))
        self.assertNotEqual(local_vars['key'], secret)
