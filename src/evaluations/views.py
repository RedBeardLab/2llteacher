from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from .models import ConversationEvaluation
from .services import EvaluationService


def _conversation_for(evaluation: ConversationEvaluation):
    return evaluation.submission.conversation


def _can_view(user, evaluation: ConversationEvaluation) -> bool:
    conversation = _conversation_for(evaluation)
    if conversation.user_id == user.id:
        return True

    homework = conversation.section.homework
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


def _is_instructor(user, evaluation: ConversationEvaluation) -> bool:
    conversation = _conversation_for(evaluation)
    if conversation.user_id == user.id:
        return False
    return _can_view(user, evaluation)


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
