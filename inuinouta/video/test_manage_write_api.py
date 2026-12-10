from unittest.mock import patch

from django.urls import reverse

from video.models import CatalogChangeLog, Song, Video
from video.test_manage_api import SONG_FIELDS, VIDEO_FIELDS, ManageApiTestCase


class ManageWriteTestCase(ManageApiTestCase):
    def video_url(self):
        return reverse('manage:video-detail', args=[self.closed.id])

    def song_url(self, song=None):
        return reverse('manage:song-detail', args=[(song or self.early_song).id])

    def create_url(self, video=None):
        return reverse('manage:song-create', args=[(video or self.closed).id])

    def post_song(self, data, key='key-1', url=None):
        headers = {} if key is None else {'Idempotency-Key': key}
        return self.client.post(
            url or self.create_url(), data, format='json', headers=headers,
        )

    def patch_json(self, url, data, **kwargs):
        return self.client.patch(url, data, format='json', **kwargs)

    def expected(self, obj):
        obj.refresh_from_db()
        return obj.updated_at.isoformat()

    def state(self):
        return (
            list(Video.objects.order_by('pk').values()),
            list(Song.objects.order_by('pk').values()),
        )

    def assert_unchanged(self, before):
        self.assertEqual(self.state(), before)
        self.assertFalse(CatalogChangeLog.objects.exists())


class ManageWritePermissionTest(ManageWriteTestCase):
    def requests(self):
        return {
            'change_video': lambda: self.patch_json(self.video_url(), {
                'title': 'new', 'expected_updated_at': self.expected(self.closed),
            }),
            'add_song': lambda: self.post_song({'title': 'new'}),
            'change_song': lambda: self.patch_json(self.song_url(), {
                'title': 'new', 'expected_updated_at': self.expected(self.early_song),
            }),
        }

    def test_without_or_with_invalid_token(self):
        before = self.state()
        for credentials in ({}, {'HTTP_AUTHORIZATION': 'Token invalid'}):
            self.client.credentials(**credentials)
            for name, send in self.requests().items():
                with self.subTest(name=name, credentials=credentials):
                    self.assertEqual(send().status_code, 401)
        self.assert_unchanged(before)

    def test_each_write_needs_exactly_its_own_permission(self):
        codenames = ('change_video', 'add_song', 'change_song')
        for granted in codenames:
            self.authenticate(granted, username=f'agent-{granted}')
            for name, send in self.requests().items():
                with self.subTest(granted=granted, request=name):
                    status = send().status_code
                    if name == granted:
                        self.assertIn(status, (200, 201))
                    else:
                        self.assertEqual(status, 403)

    def test_view_and_delete_permissions_do_not_allow_writes(self):
        self.authenticate('view_video', 'view_song', 'delete_video', 'delete_song')
        before = self.state()
        for name, send in self.requests().items():
            with self.subTest(name=name):
                self.assertEqual(send().status_code, 403)
        self.assert_unchanged(before)


@patch('video.utils.delete_thumbnail')
@patch('video.utils.save_thumbnail')
class ManageVideoPatchTest(ManageWriteTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.authenticate('change_video')

    def test_updates_allowed_fields_and_records_log(self, save, delete):
        old = self.expected(self.closed)
        changes = {
            'title': 'new title', 'is_open': True, 'is_member_only': True,
            'is_stream': False, 'unplayable': True,
            'published_at': '2026-01-02T12:00:00+09:00',
        }
        with patch('pyyoutube.Api') as api:
            response = self.patch_json(
                self.video_url(), {**changes, 'expected_updated_at': old},
                headers={'X-Request-ID': 'req-1'},
            )

        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(set(body), VIDEO_FIELDS)
        self.assertEqual({k: body[k] for k in changes}, changes)
        self.assertEqual(body['songs_count'], 2)
        self.assertNotEqual(body['updated_at'], old)
        log = CatalogChangeLog.objects.get()
        self.assertEqual(
            (log.actor, log.action, log.target_model, log.object_id, log.request_id),
            (self.user, 'update', 'video.video', self.closed.id, 'req-1'),
        )
        self.assertEqual(log.before['title'], 'closed01')
        self.assertIs(log.before['is_open'], False)
        self.assertEqual(log.after['title'], 'new title')
        self.assertEqual(log.after['published_at'], '2026-01-02T03:00:00+00:00')
        for external in (save, delete, api):
            external.assert_not_called()

    def test_returned_updated_at_can_be_used_for_the_next_update(self, *mocks):
        first = self.patch_json(self.video_url(), {
            'title': 'a', 'expected_updated_at': self.expected(self.closed),
        }).json()
        second = self.patch_json(self.video_url(), {
            'title': 'b', 'expected_updated_at': first['updated_at'],
        })
        self.assertEqual(second.status_code, 200)

    def test_stale_expected_updated_at_conflicts(self, *mocks):
        old = self.expected(self.closed)
        self.closed.save()  # e.g. edited in the Django admin
        before = self.state()
        response = self.patch_json(
            self.video_url(), {'title': 'new', 'expected_updated_at': old},
        )
        self.assertEqual(response.status_code, 409)
        self.assert_unchanged(before)

    def test_invalid_input_is_rejected(self, *mocks):
        expected = self.expected(self.closed)
        before = self.state()
        valid = {'title': 'new', 'expected_updated_at': expected}
        cases = {
            'missing expected_updated_at': {'title': 'new'},
            'nothing to change': {'expected_updated_at': expected},
            'id': {**valid, 'id': 'other'},
            'url': {**valid, 'url': 'https://example.com/'},
            'channel': {**valid, 'channel': 1},
            'channel_id': {**valid, 'channel_id': 1},
            'unknown': {**valid, 'foo': 1},
            'bad type': {**valid, 'is_open': 'maybe'},
            'too long': {**valid, 'title': 'x' * 101},
            'not an object': [valid],
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                response = self.patch_json(self.video_url(), data)
                self.assertEqual(response.status_code, 400)
        self.assert_unchanged(before)

    def test_only_json_is_accepted(self, *mocks):
        response = self.client.patch(self.video_url(), {'title': 'x'}, format='multipart')
        self.assertEqual(response.status_code, 415)

    def test_unknown_video(self, *mocks):
        response = self.patch_json(
            reverse('manage:video-detail', args=['missing']),
            {'title': 'new', 'expected_updated_at': self.expected(self.closed)},
        )
        self.assertEqual(response.status_code, 404)


class ManageSongCreateTest(ManageWriteTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.authenticate('add_song')

    def test_creates_song_and_records_log(self):
        data = {
            'title': 'new', 'artist': 'someone', 'is_original': True,
            'start_at': 30, 'end_at': 0,
        }
        response = self.post_song(data)
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(set(body), SONG_FIELDS)
        self.assertEqual(body['video_id'], self.closed.id)
        self.assertEqual({k: body[k] for k in data}, data)
        log = CatalogChangeLog.objects.get()
        self.assertEqual(
            (log.actor, log.action, log.target_model, log.object_id, log.request_id),
            (self.user, 'create', 'video.song', str(body['id']), 'key-1'),
        )
        self.assertIsNone(log.before)
        self.assertEqual(log.after['title'], 'new')
        self.assertEqual(log.after['video_id'], self.closed.id)

    def test_retry_returns_the_existing_song(self):
        first = self.post_song({'title': 'new'})
        second = self.post_song({'title': 'new'})
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(Song.objects.filter(title='new').count(), 1)
        self.assertEqual(CatalogChangeLog.objects.count(), 1)

    def test_same_key_with_different_payload_conflicts(self):
        self.post_song({'title': 'new'})
        for data in ({'title': 'other'}, {'title': 'new', 'start_at': 5}):
            with self.subTest(data=data):
                self.assertEqual(self.post_song(data).status_code, 409)
        self.assertEqual(Song.objects.count(), 4)
        self.assertEqual(CatalogChangeLog.objects.count(), 1)

    def test_key_is_scoped_to_actor_and_video(self):
        self.assertEqual(self.post_song({'title': 'new'}).status_code, 201)
        other_video = self.post_song({'title': 'new'}, url=self.create_url(self.member))
        self.assertEqual(other_video.status_code, 201)
        self.authenticate('add_song', username='another')
        self.assertEqual(self.post_song({'title': 'new'}).status_code, 201)

    def test_retry_after_the_song_was_deleted_does_not_recreate_it(self):
        song_id = self.post_song({'title': 'new'}).json()['id']
        Song.objects.filter(pk=song_id).delete()
        self.assertEqual(self.post_song({'title': 'new'}).status_code, 409)
        self.assertEqual(Song.objects.count(), 3)

    def test_invalid_input_is_rejected(self):
        before = self.state()
        cases = {
            'no title': {},
            'null title': {'title': None},
            'blank title': {'title': ''},
            'negative start_at': {'title': 'a', 'start_at': -1},
            'negative end_at': {'title': 'a', 'end_at': -1},
            'null start_at': {'title': 'a', 'start_at': None},
            'too large': {'title': 'a', 'end_at': 2**31},
            'video': {'title': 'a', 'video': self.member.id},
            'video_id': {'title': 'a', 'video_id': self.member.id},
            'unknown': {'title': 'a', 'foo': 1},
            'expected_updated_at': {'title': 'a', 'expected_updated_at': None},
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.post_song(data).status_code, 400)
        self.assert_unchanged(before)

    def test_idempotency_key_is_required(self):
        before = self.state()
        for key in (None, '', 'k' * 129):
            with self.subTest(key=key):
                self.assertEqual(self.post_song({'title': 'a'}, key=key).status_code, 400)
        self.assert_unchanged(before)

    def test_unknown_video(self):
        url = reverse('manage:song-create', args=['missing'])
        self.assertEqual(self.post_song({'title': 'a'}, url=url).status_code, 404)


class ManageSongPatchTest(ManageWriteTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate('change_song')

    def test_updates_song_and_records_log(self):
        old = self.expected(self.early_song)
        response = self.patch_json(
            self.song_url(), {'end_at': 99, 'expected_updated_at': old},
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(set(body), SONG_FIELDS)
        self.assertEqual((body['title'], body['end_at']), ('early', 99))
        self.assertNotEqual(body['updated_at'], old)
        log = CatalogChangeLog.objects.get()
        self.assertEqual((log.action, log.before['end_at'], log.after['end_at']),
                         ('update', 0, 99))
        self.assertTrue(log.request_id)

    def test_stale_or_invalid_input_changes_nothing(self):
        old = self.expected(self.early_song)
        self.early_song.save()
        current = self.expected(self.early_song)
        before = self.state()
        cases = [
            (409, {'title': 'new', 'expected_updated_at': old}),
            (400, {'title': 'new'}),
            (400, {'start_at': -1, 'expected_updated_at': current}),
            (400, {'title': None, 'expected_updated_at': current}),
            (400, {'video_id': self.member.id, 'expected_updated_at': current}),
            (400, {'video': self.member.id, 'expected_updated_at': current}),
        ]
        for status, data in cases:
            with self.subTest(data=data):
                self.assertEqual(
                    self.patch_json(self.song_url(), data).status_code, status,
                )
        self.assert_unchanged(before)


class ManageWriteRollbackTest(ManageWriteTestCase):
    def test_failure_while_logging_rolls_back_the_change(self):
        self.authenticate('change_video', 'add_song', 'change_song')
        video_at = self.expected(self.closed)
        song_at = self.expected(self.early_song)
        before = self.state()
        requests = [
            lambda: self.patch_json(
                self.video_url(), {'title': 'x', 'expected_updated_at': video_at}),
            lambda: self.patch_json(
                self.song_url(), {'title': 'x', 'expected_updated_at': song_at}),
            lambda: self.post_song({'title': 'x'}),
        ]
        with patch.object(
            CatalogChangeLog.objects, 'create', side_effect=RuntimeError('boom'),
        ):
            for send in requests:
                with self.assertRaises(RuntimeError):
                    send()
        self.assert_unchanged(before)
