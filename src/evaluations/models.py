import uuid

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class EvaluationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    UNGRADED = "ungraded", "Ungraded"
    FAILED = "failed", "Failed"


class Correctness(models.TextChoices):
    CORRECT = "correct", "Correct"
    PARTIAL = "partial", "Partially correct"
    INCORRECT = "incorrect", "Incorrect"
    UNKNOWN = "unknown", "Unknown"


class VoteStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    FAILED = "failed", "Failed"


class ConversationEvaluation(models.Model):
    """Council-based evaluation of a submitted conversation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    submission = models.OneToOneField(
        "conversations.Submission",
        on_delete=models.CASCADE,
        related_name="evaluation",
    )
    status = models.CharField(
        max_length=20,
        choices=EvaluationStatus.choices,
        default=EvaluationStatus.PENDING,
    )
    answered_question = models.BooleanField(null=True, blank=True)
    reasoning_shown = models.BooleanField(null=True, blank=True)
    correctness = models.CharField(
        max_length=20,
        choices=Correctness.choices,
        blank=True,
    )
    score = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    feedback = models.TextField(blank=True)
    evidence = models.JSONField(default=dict, blank=True)
    agreement = models.JSONField(default=dict, blank=True)
    model_name = models.CharField(max_length=100, blank=True)
    prompt_version = models.CharField(max_length=20, default="v1")
    transcript_hash = models.CharField(max_length=64, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "evaluations_conversation_evaluation"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Evaluation for {self.submission} ({self.status})"

    @property
    def is_finished(self) -> bool:
        return self.status in (EvaluationStatus.COMPLETED, EvaluationStatus.UNGRADED)

    @property
    def is_graded(self) -> bool:
        return self.status == EvaluationStatus.COMPLETED and self.score is not None

    @property
    def correctness_label(self) -> str:
        if not self.correctness:
            return "Not evaluated"
        return Correctness(self.correctness).label

    @property
    def status_label(self) -> str:
        return EvaluationStatus(self.status).label


class EvaluationVote(models.Model):
    """One council member's independent evaluation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    evaluation = models.ForeignKey(
        ConversationEvaluation,
        on_delete=models.CASCADE,
        related_name="votes",
    )
    index = models.PositiveSmallIntegerField()
    lens = models.CharField(max_length=100)
    status = models.CharField(
        max_length=20,
        choices=VoteStatus.choices,
        default=VoteStatus.PENDING,
    )
    answered_question = models.BooleanField(null=True, blank=True)
    reasoning_shown = models.BooleanField(null=True, blank=True)
    correctness = models.CharField(
        max_length=20,
        choices=Correctness.choices,
        blank=True,
    )
    evidence = models.JSONField(default=dict, blank=True)
    feedback = models.TextField(blank=True)
    raw_response = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "evaluations_evaluation_vote"
        ordering = ["index"]
        unique_together = ["evaluation", "index"]

    def __str__(self):
        return f"Vote {self.index} for evaluation {self.evaluation_id}"
