from unittest.mock import patch

from django.urls import reverse

from video.models import CatalogChangeLog, Song
from video.test_manage_write_api import ManageWriteTestCase

SONGS = [
    {'title': 'first', 'artist': 'someone', 'is_original': True,
     'start_at': 300, 'end_at': 400},
    {'title': 'second'},
    # The same title may appear twice in one video; it is not deduplicated.
    {'title': 'first', 'start_at': 100, 'end_at': 0},
]


class ImportTestCase(ManageWriteTestCase):
    def import_url(self, video=None):
        return reverse('manage:song-import', args=[(video or self.closed).id])

    def post_import(self, songs=SONGS, dry_run=False, key='key-1', url=None):
        headers = {} if key is None else {'Idempotency-Key': key}
        return self.client.post(
            url or self.import_url(), {'dry_run': dry_run, 'songs': songs},
            format='json', headers=headers,
        )


class ManageSongImportPermissionTest(ImportTestCase):
    def test_token_and_add_song_permission_are_required(self):
        before = self.state()
        for dry_run in (True, False):
            for credentials in ({}, {'HTTP_AUTHORIZATION': 'Token invalid'}):
                self.client.credentials(**credentials)
                self.assertEqual(self.post_import(dry_run=dry_run).status_code, 401)
            self.authenticate(
                'view_video', 'view_song', 'change_song', username=f'no-add-{dry_run}',
            )
            self.assertEqual(self.post_import(dry_run=dry_run).status_code, 403)
        self.assert_unchanged(before)


class ManageSongImportTest(ImportTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.authenticate('add_song')

    def test_dry_run_returns_normalized_rows_without_writing(self):
        before = self.state()
        response = self.post_import(dry_run=True, key=None)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(set(body), {'dry_run', 'video_id', 'count', 'songs'})
        self.assertEqual(
            (body['dry_run'], body['video_id'], body['count']),
            (True, self.closed.id, 3),
        )
        self.assertEqual(body['songs'][0], SONGS[0])
        self.assertEqual(body['songs'][1], {
            'title': 'second', 'artist': None, 'is_original': False,
            'start_at': 0, 'end_at': 0,
        })
        self.assert_unchanged(before)

    def test_apply_creates_songs_in_order_and_records_one_log(self):
        with patch('pyyoutube.Api') as api, patch('boto3.client') as s3:
            response = self.post_import()
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(set(body), {'dry_run', 'video_id', 'count', 'song_ids'})
        self.assertEqual(body['count'], 3)
        songs = [Song.objects.get(pk=pk) for pk in body['song_ids']]
        self.assertEqual([s.title for s in songs], ['first', 'second', 'first'])
        self.assertEqual(body['song_ids'], sorted(body['song_ids']))
        self.assertEqual({s.video_id for s in songs}, {self.closed.id})
        log = CatalogChangeLog.objects.get()
        self.assertEqual(
            (log.actor, log.action, log.target_model, log.object_id, log.request_id),
            (self.user, 'import', 'video.video', self.closed.id, 'key-1'),
        )
        self.assertEqual(log.after['video_id'], self.closed.id)
        self.assertEqual(log.after['song_ids'], body['song_ids'])
        self.assertEqual(log.after['songs'][0], SONGS[0])
        api.assert_not_called()
        s3.assert_not_called()

    def test_invalid_row_is_reported_and_nothing_is_saved(self):
        before = self.state()
        songs = [
            {'title': 'ok'},
            {'start_at': -1, 'video': self.member.id},
            {'title': 'ok'},
            {'title': 'x', 'end_at': -1},
        ]
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                response = self.post_import(songs, dry_run=dry_run)
                self.assertEqual(response.status_code, 400)
                errors = response.json()['songs']
                # Unknown keys are reported before the other fields of the row.
                self.assertEqual(
                    [(e['row'], e['field']) for e in errors],
                    [(2, 'video'), (4, 'end_at')],
                )
                self.assertTrue(all(e['messages'] for e in errors))
        self.assert_unchanged(before)

    def test_row_errors_in_dict_format(self):
        with self.settings(REST_FRAMEWORK={'LIST_SERIALIZER_ERRORS_AS_DICT': True}):
            response = self.post_import([{'title': 'ok'}, {}], dry_run=True)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            [(e['row'], e['field']) for e in response.json()['songs']],
            [(2, 'title')],
        )

    def test_invalid_body_is_rejected(self):
        before = self.state()
        row = {'title': 'a'}
        valid = {'dry_run': False, 'songs': [row]}
        cases = {
            'not an object': [valid],
            'no dry_run': {'songs': [row]},
            'bad dry_run': {**valid, 'dry_run': 'maybe'},
            'no songs': {'dry_run': False},
            'empty songs': {**valid, 'songs': []},
            'songs not a list': {**valid, 'songs': row},
            'too many songs': {**valid, 'songs': [row] * 201},
            'row not an object': {**valid, 'songs': ['a']},
            'bad type': {**valid, 'songs': [{**row, 'start_at': 'soon'}]},
            'song id': {**valid, 'songs': [{**row, 'id': self.early_song.id}]},
            'video': {**valid, 'video': self.member.id},
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                response = self.client.post(
                    self.import_url(), data, format='json',
                    headers={'Idempotency-Key': 'key-1'},
                )
                self.assertEqual(response.status_code, 400, response.content)
        self.assert_unchanged(before)

    def test_maximum_number_of_songs_is_accepted(self):
        response = self.post_import([{'title': 'a'}] * 200)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['count'], 200)

    def test_unknown_video(self):
        url = reverse('manage:song-import', args=['missing'])
        for dry_run in (True, False):
            self.assertEqual(
                self.post_import(dry_run=dry_run, url=url).status_code, 404,
            )

    def test_apply_requires_idempotency_key(self):
        before = self.state()
        for key in (None, '', 'k' * 129):
            with self.subTest(key=key):
                self.assertEqual(self.post_import(key=key).status_code, 400)
        self.assert_unchanged(before)

    def test_retry_returns_the_first_ids_without_creating(self):
        first = self.post_import()
        count = Song.objects.count()
        second = self.post_import()
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.json(), second.json())
        # Even after a song was deleted, a retry must not recreate it.
        Song.objects.filter(pk=first.json()['song_ids'][0]).delete()
        self.assertEqual(self.post_import().json(), first.json())
        self.assertEqual(Song.objects.count(), count - 1)
        self.assertEqual(CatalogChangeLog.objects.count(), 1)

    def test_same_key_with_different_payload_conflicts(self):
        self.post_import()
        before = self.state()
        for songs in (SONGS[:2], SONGS[::-1], [*SONGS, {'title': 'more'}]):
            with self.subTest(songs=songs):
                self.assertEqual(self.post_import(songs).status_code, 409)
        self.assertEqual(self.state(), before)
        self.assertEqual(CatalogChangeLog.objects.count(), 1)

    def test_key_is_scoped_to_actor_video_and_endpoint(self):
        single = self.client.post(
            self.create_url(), {'title': 'a'}, format='json',
            headers={'Idempotency-Key': 'key-1'},
        )
        self.assertEqual(single.status_code, 201)
        self.assertEqual(self.post_import().status_code, 201)
        other = self.post_import(url=self.import_url(self.member))
        self.assertEqual(other.status_code, 201)
        self.authenticate('add_song', username='another')
        self.assertEqual(self.post_import().status_code, 201)

    def test_failure_rolls_back_every_song_and_the_log(self):
        before = self.state()
        create = Song.objects.create
        calls = []

        def fail_on_second(**kwargs):
            calls.append(kwargs)
            if len(calls) == 2:
                raise RuntimeError('boom')
            return create(**kwargs)

        for target, effect in (
            (Song.objects, fail_on_second),
            (CatalogChangeLog.objects, RuntimeError('boom')),
        ):
            with patch.object(target, 'create', side_effect=effect):
                with self.assertRaises(RuntimeError):
                    self.post_import()
            self.assert_unchanged(before)
