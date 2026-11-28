from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from conversations.models import Submission

from .models import ConversationEvaluation, EvaluationStatus
from .services import EvaluationService


def _conversation_for(evaluation: ConversationEvaluation):
    return evaluation.submission.conversation


def _can_manage_homework(user, homework) -> bool:
    course = homework.course
    teacher_profile = getattr(user, "teacher_profile", None)
    if teacher_profile:
        if homework.created_by_id == teacher_profile.id:
            return True
        if course and teacher_profile.courses.filter(id=course.id).exists():
            return True

    ta_profile = getattr(user, "teacher_assistant_profile", None)
    if ta_profile and course:
        return course.is_teacher_assistant(ta_profile)

    return False


def _can_manage_submission(user, submission) -> bool:
    if submission.conversation.user_id == user.id:
        return False
    return _can_manage_homework(user, submission.conversation.section.homework)


def _can_view(user, evaluation: ConversationEvaluation) -> bool:
    conversation = _conversation_for(evaluation)
    if conversation.user_id == user.id:
        return True
    return _can_manage_homework(user, conversation.section.homework)


def _is_instructor(user, evaluation: ConversationEvaluation) -> bool:
    conversation = _conversation_for(evaluation)
    if conversation.user_id == user.id:
        return False
    return _can_view(user, evaluation)


def _redirect_back(request: HttpRequest, fallback_view: str, **kwargs) -> HttpResponse:
    redirect_to = request.POST.get("next") or request.META.get("HTTP_REFERER")
    if redirect_to and url_has_allowed_host_and_scheme(
        redirect_to,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(redirect_to)
    return redirect(fallback_view, **kwargs)


class EvaluationStatusView(View):
    """Return the current evaluation state as JSON for polling."""

    @method_decorator(login_required)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def get(self, request: HttpRequest, evaluation_id: UUID) -> HttpResponse:
        evaluation = get_object_or_404(
            ConversationEvaluation.objects.select_related(
                "submission__conversation__section__homework__course",
                "submission__conversation__section__homework__created_by",
            ),
            id=evaluation_id,
        )
        if not _can_view(request.user, evaluation):
            return HttpResponseForbidden("Access denied.")

        return JsonResponse(EvaluationService.to_view_data(evaluation))


class EvaluationRegradeView(View):
    """Allow teachers and TAs to re-run an evaluation."""

    @method_decorator(login_required)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def post(self, request: HttpRequest, evaluation_id: UUID) -> HttpResponse:
        evaluation = get_object_or_404(
            ConversationEvaluation.objects.select_related(
                "submission__conversation__section__homework__course",
                "submission__conversation__section__homework__created_by",
            ),
            id=evaluation_id,
        )
        if not _is_instructor(request.user, evaluation):
            return HttpResponseForbidden("Access denied.")

        EvaluationService.reenqueue(evaluation)
        messages.success(request, "Evaluation queued for re-run.")
        redirect_to = request.POST.get("next") or request.META.get("HTTP_REFERER")
        if redirect_to and url_has_allowed_host_and_scheme(
            redirect_to,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(redirect_to)
        return redirect(
            "homeworks:section_detail",
            homework_id=evaluation.submission.conversation.section.homework_id,
            section_id=evaluation.submission.conversation.section_id,
        )


class EvaluationSubmissionRunView(View):
    """Queue or re-queue the evaluation for one submission."""

    @method_decorator(login_required)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def post(self, request: HttpRequest, submission_id: UUID) -> HttpResponse:
        submission = get_object_or_404(
            Submission.objects.select_related(
                "conversation__section__homework__course",
                "conversation__section__homework__created_by",
                "evaluation",
            ),
            id=submission_id,
        )
        if not _can_manage_submission(request.user, submission):
            return HttpResponseForbidden("Access denied.")

        conversation = submission.conversation
        fallback_kwargs = {
            "homework_id": conversation.section.homework_id,
            "section_id": conversation.section_id,
        }

        if conversation.is_deleted:
            messages.error(request, "Cannot evaluate a deleted conversation.")
            return _redirect_back(
                request, "homeworks:section_detail", **fallback_kwargs
            )

        if not settings.AUTOCORRECTION_ENABLED:
            messages.warning(request, "Autocorrection is currently disabled.")
            return _redirect_back(
                request, "homeworks:section_detail", **fallback_kwargs
            )

        evaluation = getattr(submission, "evaluation", None)
        if evaluation is None:
            EvaluationService.enqueue_submission(submission)
            messages.success(request, "Evaluation queued.")
        elif evaluation.status in (
            EvaluationStatus.PENDING,
            EvaluationStatus.RUNNING,
        ):
            messages.info(request, "An evaluation is already in progress.")
        else:
            EvaluationService.reenqueue(evaluation)
            messages.success(request, "Evaluation queued for re-run.")

        return _redirect_back(request, "homeworks:section_detail", **fallback_kwargs)


class EvaluationHomeworkGradeView(View):
    """Queue evaluations for selected submissions in a homework."""

    @method_decorator(login_required)
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def post(self, request: HttpRequest, homework_id: UUID) -> HttpResponse:
        from homeworks.models import Homework

        homework = get_object_or_404(
            Homework.objects.select_related("course", "created_by"),
            id=homework_id,
        )
        if not _can_manage_homework(request.user, homework):
            return HttpResponseForbidden("Access denied.")

        if not settings.AUTOCORRECTION_ENABLED:
            messages.warning(request, "Autocorrection is currently disabled.")
            return _redirect_back(
                request, "homeworks:submissions", homework_id=homework.id
            )

        selected_ids: set[UUID] = set()
        invalid = 0
        for raw_id in request.POST.getlist("submission_ids"):
            try:
                selected_ids.add(UUID(raw_id))
            except (TypeError, ValueError):
                invalid += 1

        if not selected_ids:
            messages.warning(request, "No submissions were selected.")
            return _redirect_back(
                request, "homeworks:submissions", homework_id=homework.id
            )

        submissions = list(
            Submission.objects.filter(
                id__in=selected_ids,
                conversation__section__homework=homework,
                conversation__is_deleted=False,
            ).select_related(
                "conversation__section__homework__course",
                "conversation__section__homework__created_by",
                "evaluation",
            )
        )
        invalid += len(selected_ids) - len(submissions)

        result = EvaluationService.queue_submissions(submissions)
        messages.success(request, f"Queued {result.queued} evaluation(s) for grading.")
        if result.skipped:
            messages.info(
                request,
                f"Skipped {result.skipped} submission(s) that were already graded.",
            )
        invalid += result.invalid
        if invalid:
            messages.warning(
                request, f"Ignored {invalid} invalid or unrelated submission(s)."
            )

        return _redirect_back(request, "homeworks:submissions", homework_id=homework.id)
