from django.contrib import admin

from .models import ConversationEvaluation, EvaluationVote


class EvaluationVoteInline(admin.TabularInline):
    model = EvaluationVote
    extra = 0
    readonly_fields = [
        "index",
        "lens",
        "status",
        "answered_question",
        "reasoning_shown",
        "correctness",
        "evidence",
        "feedback",
        "error",
    ]


@admin.register(ConversationEvaluation)
class ConversationEvaluationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "submission",
        "status",
        "score",
        "correctness",
        "attempts",
        "created_at",
    )
    list_filter = ("status", "correctness")
    search_fields = ("submission__conversation__user__username",)
    readonly_fields = ("id", "created_at", "updated_at")
    inlines = [EvaluationVoteInline]


@admin.register(EvaluationVote)
class EvaluationVoteAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "evaluation",
        "index",
        "lens",
        "status",
        "correctness",
    )
    list_filter = ("status", "correctness")
    readonly_fields = ("id", "created_at", "updated_at")
