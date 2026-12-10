"""Authenticated management API (`/api/manage/`).

Unlike the public API, it also returns closed and member-only records.
Each view allows only the methods it implements; do not expose a ModelViewSet here.
"""

from django.db.models import Count, Prefetch
from rest_framework.authentication import TokenAuthentication
from rest_framework.generics import ListAPIView, RetrieveAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.renderers import JSONRenderer
from rest_framework.throttling import ScopedRateThrottle

from .manage_permissions import HasModelPermissions
from .manage_serializers import (
    ManageSongSerializer,
    ManageVideoSerializer,
    ManageVideoDetailSerializer,
)
from .models import Video, Song


class ManagePagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "per_page"
    max_page_size = 200


class ManageAPIMixin:
    authentication_classes = [TokenAuthentication]
    permission_classes = [HasModelPermissions]
    renderer_classes = [JSONRenderer]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "manage"


def _videos_with_songs_count():
    return Video.objects.annotate(songs_count=Count("song"))


class ManageVideoListView(ManageAPIMixin, ListAPIView):
    required_permissions = ("video.view_video",)
    serializer_class = ManageVideoSerializer
    pagination_class = ManagePagination

    def get_queryset(self):
        return _videos_with_songs_count().order_by("-published_at", "pk")


class ManageVideoDetailView(ManageAPIMixin, RetrieveAPIView):
    # The response embeds songs, so viewing songs is required as well.
    required_permissions = ("video.view_video", "video.view_song")
    serializer_class = ManageVideoDetailSerializer

    def get_queryset(self):
        songs = Song.objects.order_by("start_at", "pk")
        return _videos_with_songs_count().prefetch_related(
            Prefetch("song_set", queryset=songs)
        )


class ManageSongDetailView(ManageAPIMixin, RetrieveAPIView):
    required_permissions = ("video.view_song",)
    serializer_class = ManageSongSerializer
    queryset = Song.objects.all()
