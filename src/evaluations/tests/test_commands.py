from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Student, Teacher, User
from conversations.models import Conversation, Message, Submission
from courses.models import Course
from evaluations.models import ConversationEvaluation, EvaluationStatus
from homeworks.models import Homework, Section, SectionSolution
from llm.models import LLMConfig


@override_settings(AUTOCORRECTION_ENABLED=True)
class ProcessEvaluationsCommandTests(TestCase):
    def setUp(self):
        teacher_user = User.objects.create_user(username="teacher")
        teacher = Teacher.objects.create(user=teacher_user)
        student_user = User.objects.create_user(username="student")
        Student.objects.create(user=student_user)
        course = Course.objects.create(name="Course", code="C101")
        config = LLMConfig.objects.create(
            course=course,
            name="Default",
            model_name="reasoning-model",
            api_key="test-key",
            base_prompt="tutor",
            is_default=True,
            is_active=True,
        )
        homework = Homework.objects.create(
            title="Homework",
            description="Description",
            created_by=teacher,
            course=course,
            due_date=timezone.now(),
            llm_config=config,
        )
        section = Section.objects.create(
            homework=homework,
            title="Section",
            content="Question",
            order=1,
            solution=SectionSolution.objects.create(content="42"),
        )
        conversation = Conversation.objects.create(user=student_user, section=section)
        Message.objects.create(
            conversation=conversation,
            content="42",
            message_type="student",
        )
        self.submission = Submission.objects.create(conversation=conversation)

    @patch("evaluations.services.EvaluationService.process")
    def test_backfill_creates_evaluation(self, mock_process):
        def finish(evaluation_id):
            ConversationEvaluation.objects.filter(id=evaluation_id).update(
                status=EvaluationStatus.COMPLETED
            )

        mock_process.side_effect = finish

        call_command("process_evaluations", "--backfill", stdout=StringIO())

        evaluation = ConversationEvaluation.objects.get(submission=self.submission)
        self.assertEqual(evaluation.status, EvaluationStatus.COMPLETED)
        mock_process.assert_called_once_with(evaluation.id)

    @patch("evaluations.services.EvaluationService.process")
    def test_retry_failed_resets_status(self, mock_process):
        evaluation = ConversationEvaluation.objects.create(
            submission=self.submission,
            status=EvaluationStatus.FAILED,
            error="boom",
        )

        call_command(
            "process_evaluations",
            "--retry-failed",
            stdout=StringIO(),
        )

        evaluation.refresh_from_db()
        mock_process.assert_called_once_with(evaluation.id)
