from django.core.management.base import BaseCommand
from django.db import close_old_connections

from conversations.models import Submission
from evaluations.models import ConversationEvaluation, EvaluationStatus
from evaluations.services import EvaluationService


class Command(BaseCommand):
    help = "Process pending autocorrection evaluations and optionally backfill submissions."

    def add_arguments(self, parser):
        parser.add_argument(
            "--backfill",
            action="store_true",
            help="Create and process evaluations for submissions that do not have one.",
        )
        parser.add_argument(
            "--retry-failed",
            action="store_true",
            help="Reset failed evaluations and process them again.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=None,
            help="Maximum number of evaluations to process.",
        )

    def handle(self, *args, **options):
        close_old_connections()

        if options["backfill"]:
            self._backfill(options["limit"])

        if options["retry_failed"]:
            ConversationEvaluation.objects.filter(
                status=EvaluationStatus.FAILED
            ).update(status=EvaluationStatus.PENDING, error="")

        queryset = ConversationEvaluation.objects.filter(
            status=EvaluationStatus.PENDING
        ).order_by("created_at")
        if options["limit"]:
            queryset = queryset[: options["limit"]]

        evaluation_ids = list(queryset.values_list("id", flat=True))
        self.stdout.write(f"Processing {len(evaluation_ids)} pending evaluations...")

        for evaluation_id in evaluation_ids:
            close_old_connections()
            EvaluationService.process(evaluation_id)

        close_old_connections()
        self.stdout.write(self.style.SUCCESS("Evaluation processing complete."))

    def _backfill(self, limit: int | None) -> None:
        queryset = Submission.objects.filter(evaluation__isnull=True).select_related(
            "conversation__section__homework__llm_config",
            "conversation__section__solution",
        )
        if limit:
            queryset = queryset[:limit]

        submissions = list(queryset)
        self.stdout.write(f"Backfilling {len(submissions)} submissions...")
        for submission in submissions:
            evaluation = EvaluationService.enqueue_submission(
                submission, dispatch=False
            )
            if evaluation is not None:
                EvaluationService.process(evaluation.id)
