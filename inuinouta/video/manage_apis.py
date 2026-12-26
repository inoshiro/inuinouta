"""Authenticated management API (`/api/manage/`).

Unlike the public API, it also returns closed and member-only records.
Each view allows only the methods it implements; do not expose a ModelViewSet here.
"""

import uuid

from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import ValidationError
from rest_framework.generics import GenericAPIView, ListAPIView, RetrieveAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import JSONParser
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from . import manage_services
from .manage_permissions import HasModelPermissions
from .manage_serializers import (
    ManageSongImportSerializer,
    ManageSongSerializer,
    ManageVideoSerializer,
    ManageVideoDetailSerializer,
    ManageSongWriteSerializer,
    ManageSongUpdateSerializer,
    ManageVideoUpdateSerializer,
)
from .models import Video, Song


class ManagePagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "per_page"
    max_page_size = 200


class ManageAPIMixin:
    authentication_classes = [TokenAuthentication]
    permission_classes = [HasModelPermissions]
    parser_classes = [JSONParser]
    renderer_classes = [JSONRenderer]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "manage"


def _videos_with_songs_count():
    return Video.objects.annotate(songs_count=Count("song"))


def _validated(serializer_class, request, **kwargs):
    serializer = serializer_class(data=request.data, **kwargs)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _idempotency_key(request):
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 128:
        raise ValidationError(
            {"Idempotency-Key": ["1〜128文字の header が必須です。"]}
        )
    return key


def _row_errors(errors):
    """Flatten per-row serializer errors into `{row, field, messages}` (row is 1-based).

    Errors about the list itself (missing, empty, too long) are returned unchanged.
    """
    # Per-row errors are a list aligned with the input, or a dict keyed by index
    # (the default from DRF 3.20).
    rows = errors.items() if isinstance(errors, dict) else enumerate(errors)
    rows = list(rows)
    if not all(isinstance(row, dict) for _, row in rows):
        return errors
    return [
        {"row": index + 1, "field": field, "messages": messages}
        for index, row in rows
        for field, messages in row.items()
    ]


def _update(model, pk, serializer_class, request):
    changes = _validated(serializer_class, request, partial=True)
    # Heroku sets X-Request-ID; generate one elsewhere so every log can be traced.
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    return manage_services.update_record(
        model=model,
        pk=pk,
        actor=request.user,
        expected_updated_at=changes.pop("expected_updated_at"),
        changes=changes,
        request_id=request_id[:128],
    )


class ManageVideoListView(ManageAPIMixin, ListAPIView):
    required_permissions = ("video.view_video",)
    serializer_class = ManageVideoSerializer
    pagination_class = ManagePagination

    def get_queryset(self):
        return _videos_with_songs_count().order_by("-published_at", "pk")


class ManageVideoDetailView(ManageAPIMixin, RetrieveAPIView):
    serializer_class = ManageVideoDetailSerializer

    @property
    def required_permissions(self):
        if self.request.method == "PATCH":
            return ("video.change_video",)
        # The response embeds songs, so viewing songs is required as well.
        return ("video.view_video", "video.view_song")

    def patch(self, request, pk):
        video = _update(Video, pk, ManageVideoUpdateSerializer, request)
        video = _videos_with_songs_count().get(pk=video.pk)
        return Response(ManageVideoSerializer(video).data)

    def get_queryset(self):
        songs = Song.objects.order_by("start_at", "pk")
        return _videos_with_songs_count().prefetch_related(
            Prefetch("song_set", queryset=songs)
        )


class ManageSongDetailView(ManageAPIMixin, RetrieveAPIView):
    serializer_class = ManageSongSerializer
    queryset = Song.objects.all()

    @property
    def required_permissions(self):
        if self.request.method == "PATCH":
            return ("video.change_song",)
        return ("video.view_song",)

    def patch(self, request, pk):
        song = _update(Song, pk, ManageSongUpdateSerializer, request)
        return Response(ManageSongSerializer(song).data)


class ManageSongCreateView(ManageAPIMixin, GenericAPIView):
    required_permissions = ("video.add_song",)
    serializer_class = ManageSongWriteSerializer

    def post(self, request, video_pk):
        key = _idempotency_key(request)
        song, created = manage_services.create_song(
            video_pk=video_pk,
            actor=request.user,
            values=_validated(ManageSongWriteSerializer, request),
            idempotency_key=key,
        )
        return Response(
            ManageSongSerializer(song).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ManageSongImportView(ManageAPIMixin, GenericAPIView):
    # A dry run requires the same permission as the import it previews.
    required_permissions = ("video.add_song",)
    serializer_class = ManageSongImportSerializer

    def post(self, request, video_pk):
        video = get_object_or_404(Video, pk=video_pk)
        serializer = ManageSongImportSerializer(data=request.data)
        if not serializer.is_valid():
            errors = dict(serializer.errors)
            if "songs" in errors:
                errors["songs"] = _row_errors(errors["songs"])
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)

        songs = [
            manage_services.normalize_song(values)
            for values in serializer.validated_data["songs"]
        ]
        result = {
            "dry_run": serializer.validated_data["dry_run"],
            "video_id": video.pk,
            "count": len(songs),
        }
        if result["dry_run"]:
            return Response({**result, "songs": songs})

        song_ids, created = manage_services.import_songs(
            video_pk=video.pk,
            actor=request.user,
            songs=songs,
            idempotency_key=_idempotency_key(request),
        )
        return Response(
            {**result, "song_ids": song_ids},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
