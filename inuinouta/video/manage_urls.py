from django.urls import path

from . import manage_apis

app_name = "manage"
urlpatterns = [
    path("videos/", manage_apis.ManageVideoListView.as_view(), name="video-list"),
    path(
        "videos/<str:pk>/",
        manage_apis.ManageVideoDetailView.as_view(),
        name="video-detail",
    ),
    path(
        "videos/<str:video_pk>/songs/",
        manage_apis.ManageSongCreateView.as_view(),
        name="song-create",
    ),
    path(
        "videos/<str:video_pk>/song-imports/",
        manage_apis.ManageSongImportView.as_view(),
        name="song-import",
    ),
    path(
        "songs/<int:pk>/",
        manage_apis.ManageSongDetailView.as_view(),
        name="song-detail",
    ),
]
