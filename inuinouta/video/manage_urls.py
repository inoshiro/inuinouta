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
        "songs/<int:pk>/",
        manage_apis.ManageSongDetailView.as_view(),
        name="song-detail",
    ),
]
