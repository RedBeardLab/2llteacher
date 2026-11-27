from django.urls import path

from . import views

app_name = "evaluations"

urlpatterns = [
    path(
        "<uuid:evaluation_id>/status/",
        views.EvaluationStatusView.as_view(),
        name="status",
    ),
    path(
        "<uuid:evaluation_id>/regrade/",
        views.EvaluationRegradeView.as_view(),
        name="regrade",
    ),
]
