"""Serializers for the management API. Kept apart from the public API contract."""

from rest_framework import serializers

from .models import Video, Song


class ManageSongSerializer(serializers.ModelSerializer):
    video_id = serializers.CharField(read_only=True)

    class Meta:
        model = Song
        fields = [
            "id",
            "video_id",
            "title",
            "artist",
            "is_original",
            "start_at",
            "end_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ManageVideoSerializer(serializers.ModelSerializer):
    channel_id = serializers.IntegerField(read_only=True)
    songs_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Video
        fields = [
            "id",
            "channel_id",
            "title",
            "url",
            "is_open",
            "is_member_only",
            "is_stream",
            "unplayable",
            "published_at",
            "created_at",
            "updated_at",
            "songs_count",
        ]
        read_only_fields = fields


class ManageVideoDetailSerializer(ManageVideoSerializer):
    songs = ManageSongSerializer(many=True, source="song_set", read_only=True)

    class Meta(ManageVideoSerializer.Meta):
        fields = ManageVideoSerializer.Meta.fields + ["songs"]
        read_only_fields = fields
