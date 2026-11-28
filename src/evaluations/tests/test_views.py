from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Student, Teacher, User
from conversations.models import Conversation, Message, Submission
from courses.models import Course, CourseEnrollment
from evaluations.models import (
    ConversationEvaluation,
    Correctness,
    EvaluationStatus,
)
from evaluations.services import EvaluationService
from homeworks.models import Homework, Section, SectionSolution
from llm.models import LLMConfig


@override_settings(AUTOCORRECTION_ENABLED=True)
class EvaluationViewTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.teacher_user = User.objects.create_user(
            username="teacher", password="password123"
        )
        self.teacher = Teacher.objects.create(user=self.teacher_user)
        self.student_user = User.objects.create_user(
            username="student", password="password123"
        )
        self.student = Student.objects.create(user=self.student_user)
        self.other_user = User.objects.create_user(
            username="other", password="password123"
        )
        self.other_student = Student.objects.create(user=self.other_user)
        self.course = Course.objects.create(name="Course", code="C101")
        CourseEnrollment.objects.create(course=self.course, student=self.student)
        CourseEnrollment.objects.create(course=self.course, student=self.other_student)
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
            content="The answer is 42 because it is the value.",
            message_type="student",
        )
        self.submission = Submission.objects.create(conversation=self.conversation)
        self.evaluation = EvaluationService.enqueue_submission(
            self.submission, dispatch=False
        )
        assert self.evaluation
        self.evaluation.status = EvaluationStatus.COMPLETED
        self.evaluation.answered_question = True
        self.evaluation.reasoning_shown = True
        self.evaluation.correctness = Correctness.CORRECT
        self.evaluation.score = 100
        self.evaluation.feedback = "Well done."
        self.evaluation.evidence = {
            "answered_question": {
                "explanation": "Answer given.",
                "quotes": [{"text": "42"}],
            },
            "reasoning_shown": {
                "explanation": "Reasoning given.",
                "quotes": [{"text": "because"}],
            },
            "correctness": {
                "explanation": "Correct.",
                "quotes": [{"text": "42"}],
            },
        }
        self.evaluation.completed_at = timezone.now()
        self.evaluation.save()
        self.status_url = reverse(
            "evaluations:status", kwargs={"evaluation_id": self.evaluation.id}
        )
        self.regrade_url = reverse(
            "evaluations:regrade", kwargs={"evaluation_id": self.evaluation.id}
        )

    def test_status_requires_login(self):
        response = self.client.get(self.status_url)
        self.assertEqual(response.status_code, 302)

    def test_owner_can_view_status(self):
        self.client.login(username="student", password="password123")
        response = self.client.get(self.status_url)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "completed")
        self.assertEqual(data["score"], 100)
        self.assertTrue(data["answered_question"])
        self.assertTrue(data["reasoning_shown"])
        self.assertIn("answered_question", data["evidence"])
        self.assertIn("reasoning_shown", data["evidence"])
        self.assertIn("correctness", data["evidence"])

    def test_other_student_cannot_view_status(self):
        self.client.login(username="other", password="password123")
        response = self.client.get(self.status_url)
        self.assertEqual(response.status_code, 403)

    def test_teacher_can_view_status(self):
        self.client.login(username="teacher", password="password123")
        response = self.client.get(self.status_url)
        self.assertEqual(response.status_code, 200)

    def test_student_cannot_regrade(self):
        self.client.login(username="student", password="password123")
        response = self.client.post(self.regrade_url)
        self.assertEqual(response.status_code, 403)

    def test_teacher_can_regrade(self):
        self.client.login(username="teacher", password="password123")
        response = self.client.post(self.regrade_url)

        self.assertEqual(response.status_code, 302)
        self.evaluation.refresh_from_db()
        self.assertEqual(self.evaluation.status, EvaluationStatus.PENDING)

    def test_section_detail_shows_evaluation_to_student(self):
        self.client.login(username="student", password="password123")
        url = reverse(
            "homeworks:section_detail",
            kwargs={
                "homework_id": self.homework.id,
                "section_id": self.section.id,
            },
        )
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Autocorrection")
        self.assertContains(response, "100/100")
        self.assertContains(response, "Well done.")

    def test_section_detail_handles_missing_evaluation(self):
        self.evaluation.delete()
        self.client.login(username="student", password="password123")
        url = reverse(
            "homeworks:section_detail",
            kwargs={
                "homework_id": self.homework.id,
                "section_id": self.section.id,
            },
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Autocorrection")

    def _create_other_submission(self):
        conversation = Conversation.objects.create(
            user=self.other_user, section=self.section
        )
        Message.objects.create(
            conversation=conversation,
            content="The answer is 42.",
            message_type="student",
        )
        return Submission.objects.create(conversation=conversation)

    def _run_url(self, submission=None):
        submission = submission or self.submission
        return reverse(
            "evaluations:run_submission",
            kwargs={"submission_id": submission.id},
        )

    def _bulk_url(self):
        return reverse(
            "evaluations:grade_homework",
            kwargs={"homework_id": self.homework.id},
        )

    def test_teacher_can_run_missing_evaluation(self):
        self.evaluation.delete()
        self.client.login(username="teacher", password="password123")

        response = self.client.post(self._run_url())

        self.assertEqual(response.status_code, 302)
        evaluation = ConversationEvaluation.objects.get(submission=self.submission)
        self.assertEqual(evaluation.status, EvaluationStatus.PENDING)

    def test_student_cannot_run_submission(self):
        self.client.login(username="student", password="password123")

        response = self.client.post(self._run_url())

        self.assertEqual(response.status_code, 403)
        self.evaluation.refresh_from_db()
        self.assertEqual(self.evaluation.status, EvaluationStatus.COMPLETED)

    def test_run_existing_evaluation_requeues(self):
        self.client.login(username="teacher", password="password123")

        response = self.client.post(self._run_url())

        self.assertEqual(response.status_code, 302)
        self.evaluation.refresh_from_db()
        self.assertEqual(self.evaluation.status, EvaluationStatus.PENDING)

    def test_unrelated_teacher_cannot_run_submission(self):
        other_teacher_user = User.objects.create_user(
            username="otherteacher", password="password123"
        )
        Teacher.objects.create(user=other_teacher_user)
        self.client.login(username="otherteacher", password="password123")

        response = self.client.post(self._run_url())

        self.assertEqual(response.status_code, 403)

    def test_bulk_grades_selected_missing_submissions(self):
        self.evaluation.delete()
        other_submission = self._create_other_submission()
        self.client.login(username="teacher", password="password123")

        response = self.client.post(
            self._bulk_url(),
            {"submission_ids": [str(self.submission.id), str(other_submission.id)]},
        )

        self.assertEqual(response.status_code, 302)
        for submission in (self.submission, other_submission):
            evaluation = ConversationEvaluation.objects.get(submission=submission)
            self.assertEqual(evaluation.status, EvaluationStatus.PENDING)

    def test_bulk_skips_completed_evaluations(self):
        other_submission = self._create_other_submission()
        self.client.login(username="teacher", password="password123")

        response = self.client.post(
            self._bulk_url(),
            {"submission_ids": [str(self.submission.id), str(other_submission.id)]},
        )

        self.assertEqual(response.status_code, 302)
        self.evaluation.refresh_from_db()
        self.assertEqual(self.evaluation.status, EvaluationStatus.COMPLETED)
        other_evaluation = ConversationEvaluation.objects.get(
            submission=other_submission
        )
        self.assertEqual(other_evaluation.status, EvaluationStatus.PENDING)

    def test_bulk_ignores_submission_from_another_homework(self):
        other_homework = Homework.objects.create(
            title="Other Homework",
            description="Description",
            created_by=self.teacher,
            course=self.course,
            due_date=timezone.now(),
            llm_config=self.config,
        )
        other_section = Section.objects.create(
            homework=other_homework,
            title="Other Section",
            content="Question",
            order=1,
            solution=SectionSolution.objects.create(content="42"),
        )
        other_conversation = Conversation.objects.create(
            user=self.student_user, section=other_section
        )
        Message.objects.create(
            conversation=other_conversation,
            content="42",
            message_type="student",
        )
        other_submission = Submission.objects.create(conversation=other_conversation)
        self.client.login(username="teacher", password="password123")

        response = self.client.post(
            self._bulk_url(), {"submission_ids": [str(other_submission.id)]}
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            ConversationEvaluation.objects.filter(submission=other_submission).exists()
        )

    def test_bulk_requires_instructor(self):
        self.client.login(username="student", password="password123")

        response = self.client.post(
            self._bulk_url(), {"submission_ids": [str(self.submission.id)]}
        )

        self.assertEqual(response.status_code, 403)

    def test_submissions_page_shows_grade_controls(self):
        self.evaluation.delete()
        self.client.login(username="teacher", password="password123")
        url = reverse("homeworks:submissions", kwargs={"homework_id": self.homework.id})

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Grade All Selected")
        self.assertContains(response, "Select all needing grading")
        self.assertContains(response, 'name="submission_ids"')
        self.assertContains(response, "Grade")

    def test_submissions_page_shows_regrade_for_completed(self):
        self.client.login(username="teacher", password="password123")
        url = reverse("homeworks:submissions", kwargs={"homework_id": self.homework.id})

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Regrade")

    def test_conversation_detail_shows_run_autocorrection(self):
        self.evaluation.delete()
        self.client.login(username="teacher", password="password123")
        url = reverse(
            "conversations:detail",
            kwargs={"conversation_id": self.conversation.id},
        )

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Run autocorrection")
