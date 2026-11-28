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
    path(
        "submission/<uuid:submission_id>/run/",
        views.EvaluationSubmissionRunView.as_view(),
        name="run_submission",
    ),
    path(
        "homework/<uuid:homework_id>/grade/",
        views.EvaluationHomeworkGradeView.as_view(),
        name="grade_homework",
    ),
]
