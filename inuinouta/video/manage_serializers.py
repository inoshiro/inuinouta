"""Serializers for the management API. Kept apart from the public API contract."""

from collections.abc import Mapping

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


class StrictFieldsMixin:
    """Reject unknown or read-only keys instead of silently ignoring them."""

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError(
                    {name: ["この項目は指定できません。"] for name in unknown}
                )
        return super().to_internal_value(data)


class ExpectedUpdatedAtMixin(serializers.Serializer):
    """PATCH input: `expected_updated_at` is mandatory even though the update is partial."""

    expected_updated_at = serializers.DateTimeField(write_only=True)

    def validate(self, attrs):
        if "expected_updated_at" not in attrs:
            raise serializers.ValidationError(
                {"expected_updated_at": ["この項目は必須です。"]}
            )
        if len(attrs) == 1:
            raise serializers.ValidationError("変更する項目を指定してください。")
        return attrs


class ManageSongWriteSerializer(StrictFieldsMixin, serializers.ModelSerializer):
    # 2147483647 is the upper bound of PostgreSQL integer columns.
    start_at = serializers.IntegerField(
        required=False, min_value=0, max_value=2147483647
    )
    end_at = serializers.IntegerField(
        required=False, min_value=0, max_value=2147483647
    )

    class Meta:
        model = Song
        fields = ["title", "artist", "is_original", "start_at", "end_at"]
        # The column is nullable, but Song.__str__ requires a title.
        extra_kwargs = {
            "title": {"required": True, "allow_null": False, "allow_blank": False},
        }


# Fixed cap per import request; well above the size of a usual singing stream.
MAX_IMPORT_SONGS = 200


class ManageSongImportSerializer(StrictFieldsMixin, serializers.Serializer):
    # Required, so that an omitted flag can never write by accident.
    dry_run = serializers.BooleanField(required=True)
    songs = ManageSongWriteSerializer(
        many=True, allow_empty=False, max_length=MAX_IMPORT_SONGS
    )


class ManageSongUpdateSerializer(ExpectedUpdatedAtMixin, ManageSongWriteSerializer):
    class Meta(ManageSongWriteSerializer.Meta):
        fields = ManageSongWriteSerializer.Meta.fields + ["expected_updated_at"]


class ManageVideoUpdateSerializer(
    StrictFieldsMixin, ExpectedUpdatedAtMixin, serializers.ModelSerializer
):
    class Meta:
        model = Video
        fields = [
            "title",
            "is_open",
            "is_member_only",
            "is_stream",
            "unplayable",
            "published_at",
            "expected_updated_at",
        ]
