"""Transactional writes for the management API.

Each function saves the change and its CatalogChangeLog in one transaction.
Inputs must already be validated by the serializers in `manage_serializers`.
"""

from datetime import datetime, timezone

from django.db import transaction
from rest_framework.exceptions import APIException, NotFound

from .models import CatalogChangeLog, Song, Video

SONG_FIELDS = ("title", "artist", "is_original", "start_at", "end_at")
VIDEO_FIELDS = (
    "title",
    "is_open",
    "is_member_only",
    "is_stream",
    "unplayable",
    "published_at",
)


class Conflict(APIException):
    status_code = 409
    default_detail = "競合が発生しました。"
    default_code = "conflict"


def _lock(model, pk):
    """Return the row locked until the end of the surrounding transaction."""
    try:
        return model.objects.select_for_update().get(pk=pk)
    except model.DoesNotExist:
        raise NotFound()


def _snapshot(instance):
    """JSON-serializable state of the writable fields, for the audit log."""
    fields = SONG_FIELDS if isinstance(instance, Song) else VIDEO_FIELDS
    values = {"id": instance.pk}
    if isinstance(instance, Song):
        values["video_id"] = instance.video_id
    values.update({name: getattr(instance, name) for name in (*fields, "updated_at")})
    return {
        name: value.astimezone(timezone.utc).isoformat()
        if isinstance(value, datetime)
        else value
        for name, value in values.items()
    }


def _record(actor, action, instance, request_id, before=None):
    CatalogChangeLog.objects.create(
        actor=actor,
        action=action,
        target_model=instance._meta.label_lower,
        object_id=str(instance.pk),
        before=before,
        after=_snapshot(instance),
        request_id=request_id,
    )


@transaction.atomic
def update_record(*, model, pk, actor, changes, expected_updated_at, request_id):
    """Partially update a Video or Song, unless it changed since it was read."""
    instance = _lock(model, pk)
    if instance.updated_at != expected_updated_at:
        raise Conflict(
            "他の更新が行われています。最新の値を取得してからやり直してください。"
        )
    before = _snapshot(instance)
    for name, value in changes.items():
        setattr(instance, name, value)
    instance.save(update_fields=[*changes, "updated_at"])
    _record(actor, CatalogChangeLog.Action.UPDATE, instance, request_id, before)
    return instance


def normalize_song(values):
    """Fill the omitted fields of validated Song input with the model defaults."""
    return {
        name: values.get(name, Song._meta.get_field(name).get_default())
        for name in SONG_FIELDS
    }


@transaction.atomic
def create_song(*, video_pk, actor, values, idempotency_key):
    """Create a Song once per (actor, video, idempotency key).

    Return `(song, created)`. The create log is the record of used keys.
    """
    # Locking the parent video serializes concurrent retries of the same request,
    # so the key lookup below sees any create committed by an earlier one.
    video = _lock(Video, video_pk)
    previous = CatalogChangeLog.objects.filter(
        actor=actor,
        action=CatalogChangeLog.Action.CREATE,
        target_model=Song._meta.label_lower,
        request_id=idempotency_key,
        after__video_id=video.pk,
    ).first()

    if previous is None:
        song = Song.objects.create(video=video, **values)
        _record(actor, CatalogChangeLog.Action.CREATE, song, idempotency_key)
        return song, True

    requested = normalize_song(values)
    if any(previous.after[name] != value for name, value in requested.items()):
        raise Conflict("この Idempotency-Key は別の内容で使用済みです。")
    song = Song.objects.filter(pk=previous.object_id).first()
    if song is None:
        raise Conflict("この Idempotency-Key で作成した楽曲は削除されています。")
    return song, False


@transaction.atomic
def import_songs(*, video_pk, actor, songs, idempotency_key):
    """Append Songs to a Video once per (actor, video, idempotency key).

    `songs` are normalized with `normalize_song`. Return `(song_ids, created)`.
    A retry returns the IDs created first, even if some were deleted since.
    """
    # Same serialization of concurrent retries as in create_song.
    video = _lock(Video, video_pk)
    previous = CatalogChangeLog.objects.filter(
        actor=actor,
        action=CatalogChangeLog.Action.IMPORT,
        target_model=Video._meta.label_lower,
        object_id=video.pk,
        request_id=idempotency_key,
    ).first()

    if previous is not None:
        if previous.after["songs"] != songs:
            raise Conflict("この Idempotency-Key は別の内容で使用済みです。")
        return previous.after["song_ids"], False

    # One by one: bulk_create does not return IDs on every database.
    song_ids = [Song.objects.create(video=video, **values).pk for values in songs]
    CatalogChangeLog.objects.create(
        actor=actor,
        action=CatalogChangeLog.Action.IMPORT,
        target_model=Video._meta.label_lower,
        object_id=video.pk,
        after={"video_id": video.pk, "song_ids": song_ids, "songs": songs},
        request_id=idempotency_key,
    )
    return song_ids, True
