from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Student, Teacher, User
from conversations.models import Conversation, Message, Submission
from courses.models import Course
from evaluations.models import (
    ConversationEvaluation,
    Correctness,
    EvaluationStatus,
    EvaluationVote,
    VoteStatus,
)
from evaluations.services import EvaluationService
from homeworks.models import Homework, Section, SectionSolution
from llm.models import LLMConfig
from llm.services import FunctionCall, LLMResponseWithTools


def make_payload(
    correctness: str = Correctness.CORRECT,
    answered: bool = True,
    reasoning: bool = True,
    feedback: str = "Good work.",
) -> dict:
    return {
        "answered_question": answered,
        "reasoning_shown": reasoning,
        "correctness": correctness,
        "feedback": feedback,
        "evidence": {
            "answered_question": {
                "explanation": "The student stated an answer.",
                "quotes": [{"message_id": "m1", "role": "student", "text": "42"}],
            },
            "reasoning_shown": {
                "explanation": "The student explained the steps.",
                "quotes": [
                    {"message_id": "m1", "role": "student", "text": "Because..."}
                ],
            },
            "correctness": {
                "explanation": "The answer matches the reference solution.",
                "quotes": [{"message_id": "m1", "role": "student", "text": "42"}],
                "reference_solution_quote": "42",
            },
        },
    }


@override_settings(AUTOCORRECTION_ENABLED=True)
class EvaluationServiceTestCase(TestCase):
    def setUp(self):
        self.teacher_user = User.objects.create_user(
            username="teacher",
            email="teacher@example.com",
            password="password123",
        )
        self.teacher = Teacher.objects.create(user=self.teacher_user)
        self.student_user = User.objects.create_user(
            username="student",
            email="student@example.com",
            password="password123",
        )
        self.student = Student.objects.create(user=self.student_user)
        self.course = Course.objects.create(name="Course", code="C101")
        self.config = LLMConfig.objects.create(
            course=self.course,
            name="Default",
            model_name="reasoning-model",
            api_key="test-key",
            base_prompt="tutor",
            is_default=True,
            is_active=True,
        )
        self.homework = Homework.objects.create(
            title="Homework",
            description="Description",
            created_by=self.teacher,
            course=self.course,
            due_date=timezone.now(),
            llm_config=self.config,
        )
        self.section = Section.objects.create(
            homework=self.homework,
            title="Section",
            content="What is the answer?",
            order=1,
            solution=SectionSolution.objects.create(content="42"),
        )
        self.conversation = Conversation.objects.create(
            user=self.student_user, section=self.section
        )
        Message.objects.create(
            conversation=self.conversation,
            content="What is the answer?",
            message_type="ai",
        )
        Message.objects.create(
            conversation=self.conversation,
            content="The answer is 42 because it is the value.",
            message_type="student",
        )
        self.submission = Submission.objects.create(conversation=self.conversation)

    def _mock_llm(self, reviewer_payload=None, aggregator_payload=None):
        reviewer_payload = reviewer_payload or make_payload()
        aggregator_payload = aggregator_payload or make_payload()

        def fake_generate(*args, **kwargs):
            messages = kwargs["messages"]
            user_content = messages[-1]["content"]
            payload = (
                aggregator_payload
                if "Independent reviewer evaluations:" in user_content
                else reviewer_payload
            )
            return LLMResponseWithTools(
                success=True,
                function_calls=[
                    FunctionCall(
                        id=str(uuid4()),
                        name="submit_evaluation",
                        arguments=payload,
                    )
                ],
            )

        return fake_generate

    @override_settings(AUTOCORRECTION_ENABLED=True)
    def test_enqueue_submission_creates_pending_evaluation(self):
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )

        self.assertIsNotNone(evaluation)
        assert evaluation
        self.assertEqual(evaluation.status, EvaluationStatus.PENDING)
        self.assertTrue(evaluation.transcript_hash)

    @override_settings(AUTOCORRECTION_ENABLED=False)
    def test_enqueue_submission_disabled(self):
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )

        self.assertIsNone(evaluation)
        self.assertFalse(ConversationEvaluation.objects.exists())

    def test_enqueue_submission_skips_unchanged_completed_evaluation(self):
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        evaluation.status = EvaluationStatus.COMPLETED
        evaluation.save()

        again = EvaluationService.enqueue_submission(self.submission, dispatch=False)

        assert again
        self.assertEqual(again.id, evaluation.id)
        self.assertEqual(again.status, EvaluationStatus.COMPLETED)

    @patch("evaluations.services.LLMService.generate_with_tools")
    def test_process_runs_council_and_aggregator(self, mock_generate):
        mock_generate.side_effect = self._mock_llm()
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation

        EvaluationService.process(evaluation.id)

        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.COMPLETED)
        self.assertEqual(evaluation.correctness, Correctness.CORRECT)
        self.assertEqual(evaluation.score, 100)
        self.assertTrue(evaluation.answered_question)
        self.assertTrue(evaluation.reasoning_shown)
        self.assertEqual(evaluation.votes.count(), 3)
        self.assertEqual(
            evaluation.votes.filter(status=VoteStatus.COMPLETED).count(), 3
        )
        for key in ("answered_question", "reasoning_shown", "correctness"):
            self.assertIn(key, evaluation.evidence)
        for vote in evaluation.votes.all():
            for key in ("answered_question", "reasoning_shown", "correctness"):
                self.assertIn(key, vote.evidence)
        self.assertEqual(mock_generate.call_count, 4)
        self.assertEqual(evaluation.agreement["agreeing_votes"], 3)

        for call in mock_generate.call_args_list:
            self.assertNotIn("temperature", call.kwargs)

    @patch("evaluations.services.LLMService.generate_with_tools")
    def test_process_without_solution_marks_ungraded(self, mock_generate):
        self.section.solution = None
        self.section.save(update_fields=["solution"])
        mock_generate.side_effect = self._mock_llm()

        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        EvaluationService.process(evaluation.id)

        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.UNGRADED)
        self.assertEqual(evaluation.correctness, Correctness.UNKNOWN)
        self.assertIsNone(evaluation.score)

    @patch("evaluations.services.LLMService.generate_with_tools")
    def test_process_requires_quorum(self, mock_generate):
        failure = LLMResponseWithTools(success=False, error="boom")
        mock_generate.side_effect = [failure, failure, failure]

        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        with override_settings(EVALUATION_MAX_ATTEMPTS=1):
            EvaluationService.process(evaluation.id)

        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.FAILED)
        self.assertEqual(evaluation.votes.count(), 3)

    @patch("evaluations.services.LLMService.generate_with_tools")
    def test_process_rejects_missing_evidence(self, mock_generate):
        payload = make_payload()
        del payload["evidence"]["reasoning_shown"]
        mock_generate.return_value = LLMResponseWithTools(
            success=True,
            function_calls=[
                FunctionCall(
                    id=str(uuid4()),
                    name="submit_evaluation",
                    arguments=payload,
                )
            ],
        )

        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        with override_settings(EVALUATION_MAX_ATTEMPTS=1):
            EvaluationService.process(evaluation.id)

        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.FAILED)

    def test_compute_score_boundaries(self):
        self.assertEqual(
            EvaluationService.compute_score(
                Correctness.CORRECT, answered_question=True, reasoning_shown=True
            ),
            100,
        )
        self.assertEqual(
            EvaluationService.compute_score(
                Correctness.CORRECT, answered_question=True, reasoning_shown=False
            ),
            75,
        )
        self.assertEqual(
            EvaluationService.compute_score(
                Correctness.PARTIAL, answered_question=True, reasoning_shown=True
            ),
            70,
        )
        self.assertEqual(
            EvaluationService.compute_score(
                Correctness.INCORRECT, answered_question=True, reasoning_shown=True
            ),
            20,
        )
        self.assertIsNone(
            EvaluationService.compute_score(
                Correctness.UNKNOWN, answered_question=True, reasoning_shown=True
            )
        )

    @patch("evaluations.services.EvaluationService.enqueue_submission")
    def test_submit_section_enqueues_evaluation(self, mock_enqueue):
        from conversations.services import SubmissionService

        self.submission.delete()

        result = SubmissionService.submit_section(self.student_user, self.conversation)

        self.assertTrue(result.success)
        mock_enqueue.assert_called_once()
        called_submission = mock_enqueue.call_args.args[0]
        self.assertEqual(called_submission.conversation_id, self.conversation.id)

    def test_reenqueue_resets_result_and_votes(self):
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        EvaluationVote.objects.create(
            evaluation=evaluation,
            index=0,
            lens="test",
            status=VoteStatus.COMPLETED,
        )
        evaluation.status = EvaluationStatus.COMPLETED
        evaluation.score = 100
        evaluation.feedback = "old"
        evaluation.save()

        EvaluationService.reenqueue(evaluation)

        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.PENDING)
        self.assertIsNone(evaluation.score)
        self.assertEqual(evaluation.feedback, "")
        self.assertEqual(evaluation.votes.count(), 0)

    def test_queue_submissions_queues_missing_evaluations(self):
        result = EvaluationService.queue_submissions([self.submission])

        self.assertEqual(result.queued, 1)
        self.assertEqual(result.skipped, 0)
        self.assertEqual(
            ConversationEvaluation.objects.get(submission=self.submission).status,
            EvaluationStatus.PENDING,
        )

    def test_queue_submissions_skips_completed_evaluations(self):
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        evaluation.status = EvaluationStatus.COMPLETED
        evaluation.save()

        result = EvaluationService.queue_submissions([self.submission])

        self.assertEqual(result.queued, 0)
        self.assertEqual(result.skipped, 1)
        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.COMPLETED)

    def test_queue_submissions_retries_failed_evaluations(self):
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        evaluation.status = EvaluationStatus.FAILED
        evaluation.save()

        result = EvaluationService.queue_submissions([self.submission])

        self.assertEqual(result.queued, 1)
        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.PENDING)

    def test_queue_submissions_can_regrade_completed_evaluations(self):
        evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert evaluation
        evaluation.status = EvaluationStatus.COMPLETED
        evaluation.save()

        result = EvaluationService.queue_submissions([self.submission], regrade=True)

        self.assertEqual(result.queued, 1)
        evaluation.refresh_from_db()
        self.assertEqual(evaluation.status, EvaluationStatus.PENDING)

    @override_settings(AUTOCORRECTION_ENABLED=False)
    def test_queue_submissions_respects_disabled_flag(self):
        result = EvaluationService.queue_submissions([self.submission])

        self.assertEqual(result.queued, 0)
        self.assertEqual(result.skipped, 1)
        self.assertFalse(ConversationEvaluation.objects.exists())
