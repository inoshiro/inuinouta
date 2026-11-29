from rest_framework.viewsets import ReadOnlyModelViewSet

from .api_utils import EnvelopeMixin
from .models import Video, Song
from .serializers import (
    VideoListSerializer,
    VideoDetailSerializer,
    SongSerializer,
    RandomSerializer,
)


class VideoViewSet(EnvelopeMixin, ReadOnlyModelViewSet):
    queryset = (
        Video.objects.filter(is_open=True, is_member_only=False)
        .prefetch_related("song_set")
    )
    serializer_class = VideoListSerializer  # デフォルトは一覧用
    list_key = "videos"
    detail_key = "video"
    sort_fields = ("id", "title", "published_at")

    def get_serializer_class(self):
        """一覧表示と詳細表示で異なるシリアライザーを使用"""
        if self.action == "retrieve":
            return VideoDetailSerializer
        return VideoListSerializer


class SongViewSet(EnvelopeMixin, ReadOnlyModelViewSet):
    queryset = (
        Song.objects.filter(video__is_open=True, video__is_member_only=False)
        .select_related("video")
        .order_by("pk")
    )
    serializer_class = SongSerializer
    list_key = "songs"
    detail_key = "song"
    sort_fields = ("id", "title", "artist", "start_at", "video.published_at")


class RandomViewSet(EnvelopeMixin, ReadOnlyModelViewSet):
    queryset = (
        Song.objects.order_by("?")
        .filter(video__is_open=True, video__is_member_only=False)
        .select_related("video")
    )
    serializer_class = RandomSerializer
    list_key = "songs"
    detail_key = "song"
