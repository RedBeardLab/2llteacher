"""
Homework Service

This module provides services for managing homework assignments and their sections.
Following a testable-first approach with typed data contracts.
"""

from dataclasses import dataclass
from typing import Any, List
from uuid import UUID
from enum import Enum, StrEnum
from datetime import datetime
import logging
from collections import defaultdict

from django.db import transaction
from llteacher.tracing import traced, record_exception

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from accounts.models import Teacher, Student
    from .models import Homework

logger = logging.getLogger(__name__)


class SectionStatus(str, Enum):
    """Enumeration of possible section status values."""

    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    IN_PROGRESS_OVERDUE = "in_progress_overdue"
    SUBMITTED = "submitted"
    OVERDUE = "overdue"


class ParticipationStatus(StrEnum):
    """Enumeration of possible student participation status values."""

    NO_INTERACTION = "no_interaction"
    PARTIAL = "partial"
    ACTIVE = "active"


# Data Contracts
@dataclass
class SectionCreateData:
    title: str
    content: str
    order: int
    solution: str | None = None
    section_type: str = "conversation"


@dataclass
class HomeworkCreateData:
    title: str
    sections: list[SectionCreateData]
    course_id: UUID  # Required - every homework belongs to a course
    due_date: datetime
    description: str = ""
    llm_config: UUID | None = None
    homework_type: str = "published"
    publish_at: datetime | None = None
    widgets: list[dict] | None = None


@dataclass
class HomeworkCreateResult:
    homework_id: UUID
    section_ids: list[UUID]
    success: bool = True
    error: str | None = None


@dataclass
class SectionData:
    """Unified data structure for section information used across services and views."""

    id: UUID
    title: str
    content: str
    order: int
    solution_content: str | None
    created_at: datetime
    updated_at: datetime
    section_type: str = "conversation"
    # Progress tracking fields (available when progress is calculated)
    status: SectionStatus | None = None
    conversation_id: UUID | None = None
    answer_count: int = 0
    # Teacher test conversations (populated in view for teachers/TAs)
    conversations: list[dict] | None = None

    @property
    def has_solution(self) -> bool:
        """Check if section has a solution."""
        return self.solution_content is not None


@dataclass
class HomeworkProgressData:
    homework_id: UUID
    sections_progress: list[SectionData]


@dataclass
class WidgetData:
    """Data structure for widget information."""

    id: UUID
    pre_prompt: str
    post_prompt: str
    order: int
    pre_value: int | None = None
    post_value: int | None = None
    pre_submitted_at: datetime | None = None
    post_submitted_at: datetime | None = None
    is_post: bool = False  # True if next needed is post, False if pre
    difference: int | None = None  # Computed: post_value - pre_value


@dataclass
class WidgetProgressData:
    """Data structure for widget progress."""

    homework_id: UUID
    widgets: list[WidgetData]
    all_pre_answered: bool
    all_post_answered: bool


# Missing data contracts that need to be defined
@dataclass
class HomeworkDetailData:
    """Data contract for detailed homework information including sections"""

    id: UUID
    title: str
    description: str
    due_date: datetime | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    llm_config: UUID | None = None
    sections: list[SectionData] | None = None


@dataclass
class HomeworkUpdateData:
    """Data contract for updating homework"""

    title: str | None = None
    description: str | None = None
    due_date: datetime | None = None
    llm_config: UUID | None = None
    sections_to_update: list[Any] | None = None  # Will be defined with proper type
    sections_to_create: list[SectionCreateData] | None = None
    sections_to_delete: list[UUID] | None = None
    homework_type: str | None = None
    publish_at: datetime | None = None
    widgets_to_update: list[Any] | None = None
    widgets_to_create: list[Any] | None = None
    widgets_to_delete: list[UUID] | None = None


@dataclass
class HomeworkUpdateResult:
    """Result of updating a homework assignment"""

    success: bool = True
    error: str | None = None
    homework_id: UUID | None = None
    updated_section_ids: list[UUID] | None = None
    created_section_ids: list[UUID] | None = None
    deleted_section_ids: list[UUID] | None = None
    updated_widget_ids: list[UUID] | None = None
    created_widget_ids: list[UUID] | None = None
    deleted_widget_ids: list[UUID] | None = None


# New data contracts for submissions view
@dataclass
class StudentConversationData:
    """Data structure for a student's conversation in the submissions view."""

    conversation_id: UUID
    section_title: str
    section_order: int
    created_at: datetime
    updated_at: datetime
    message_count: int
    is_submitted: bool
    is_deleted: bool
    submission_date: datetime | None
    paste_event_count: int = 0
    evaluation_status: str | None = None
    evaluation_score: int | None = None
    evaluation_correctness: str | None = None
    submission_id: UUID | None = None


@dataclass
class StudentSectionStatus:
    """Data structure for a student's status on a specific section."""

    section_id: UUID
    section_title: str
    section_order: int
    has_conversation: bool
    conversations: list[
        StudentConversationData
    ]  # All conversations for this section, sorted chronologically
    is_missing: bool  # True if student has no conversations for this section
    latest_conversation_date: datetime | None
    submission_count: int  # Number of submitted conversations for this section
    section_type: str = "conversation"
    answer_count: int = 0  # For non-interactive sections
    latest_answer: str | None = None  # Most recent answer text
    latest_answer_date: datetime | None = None  # Date of most recent answer


@dataclass
class StudentSubmissionSummary:
    """Data structure for a student's overall submission summary."""

    student_id: UUID
    student_name: str
    student_username: str
    student_email: str
    has_interactions: bool
    section_statuses: list[
        StudentSectionStatus
    ]  # All sections, ordered by section number
    total_conversations: int
    submitted_count: int
    sections_started: int
    missing_sections: int  # Number of sections with no conversations
    last_activity: datetime | None
    participation_status: ParticipationStatus
    widget_progress: list[WidgetData] | None = None


@dataclass
class HomeworkSubmissionsData:
    """Data structure for the homework submissions view."""

    homework_id: UUID
    homework_title: str
    homework_due_date: datetime | None
    total_sections: int
    students: list[StudentSubmissionSummary]
    total_students: int
    active_students: int
    inactive_students: int
    total_submissions: int


# Data contracts for matrix view
@dataclass
class HomeworkMatrixCell:
    """Represents a cell in the matrix (student x homework intersection)."""

    homework_id: UUID
    student_id: UUID
    status: SectionStatus
    submitted_sections: int
    total_sections: int
    completion_percentage: int
    last_activity: datetime | None
    total_conversations: int
    answer_count: int = 0


@dataclass
class StudentMatrixRow:
    """Represents a student row in the matrix."""

    student_id: UUID
    student_name: str
    student_first_name: str
    student_last_name: str
    student_email: str
    homework_cells: list[HomeworkMatrixCell]
    total_submissions: int
    total_homeworks: int
    overall_completion_percentage: int

    @property
    def student_name_csv_format(self) -> str:
        """Return student name in 'LastName, FirstName' format for CSV export."""
        if self.student_last_name and self.student_first_name:
            return f"{self.student_last_name}, {self.student_first_name}"
        elif self.student_last_name:
            return self.student_last_name
        elif self.student_first_name:
            return self.student_first_name
        else:
            return self.student_name  # Fallback to display name


@dataclass
class HomeworkMatrixData:
    """Complete matrix data structure."""

    homeworks: list[tuple[UUID, str, datetime]]  # (id, title, due_date)
    student_rows: list[StudentMatrixRow]
    total_students: int
    total_homeworks: int
    total_submissions: int


class HomeworkService:
    """
    Service class for homework-related business logic.

    This service follows a testable-first approach with clear data contracts
    and properly typed methods for easier testing and maintenance.
    """

    @staticmethod
    @traced
    def create_homework_with_sections(
        data: HomeworkCreateData, teacher: "Teacher"
    ) -> HomeworkCreateResult:
        """
        Create a new homework assignment with multiple sections.

        Args:
            data: Typed data object containing homework details
            teacher: Teacher object who is creating the homework

        Returns:
            HomeworkCreateResult object with operation results
        """
        from .models import Homework, HomeworkType, Section, SectionSolution

        # Validate data
        if not data.title.strip():
            return HomeworkCreateResult(
                homework_id=None,  # type: ignore
                section_ids=[],
                success=False,
                error="Title cannot be empty",
            )

        try:
            with transaction.atomic():
                # Draft and scheduled homework stay hidden until explicitly published.
                is_hidden = data.homework_type in {
                    HomeworkType.DRAFT,
                    HomeworkType.SCHEDULED,
                }
                homework = Homework.objects.create(
                    title=data.title,
                    description=data.description,
                    due_date=data.due_date,
                    created_by=teacher,
                    course_id=data.course_id,
                    llm_config_id=data.llm_config,
                    homework_type=data.homework_type,
                    publish_at=data.publish_at,
                    is_hidden=is_hidden,
                )

                # Create sections
                section_ids: list[UUID] = []
                for section_data in data.sections:
                    # Create section
                    section = Section.objects.create(
                        homework=homework,
                        title=section_data.title,
                        content=section_data.content,
                        order=section_data.order,
                        section_type=section_data.section_type,
                    )

                    # Create solution if provided
                    if section_data.solution:
                        solution = SectionSolution.objects.create(
                            content=section_data.solution
                        )
                        section.solution = solution
                        section.save()

                    section_ids.append(section.id)

                # Create widgets if provided
                if data.widgets:
                    from .models import HomeworkProgressWidget

                    for widget_data in data.widgets:
                        HomeworkProgressWidget.objects.create(
                            homework=homework,
                            pre_prompt=widget_data.get("pre_prompt", ""),
                            post_prompt=widget_data.get("post_prompt", ""),
                            order=widget_data.get("order", 1),
                        )

                return HomeworkCreateResult(
                    homework_id=homework.id, section_ids=section_ids
                )
        except Exception as e:
            logger.exception("Failed to create homework with sections")
            record_exception(e)
            return HomeworkCreateResult(
                homework_id=None,  # type: ignore
                section_ids=[],
                success=False,
                error=str(e),
            )

    @staticmethod
    def publish_homework(homework_id: UUID) -> "HomeworkUpdateResult":
        """Immediately publish a draft homework.

        Sets is_hidden=False, homework_type='published', publish_at=None.
        is_hidden is the access-control source of truth.
        """
        from .models import Homework, HomeworkType

        try:
            homework = Homework.objects.get(id=homework_id)
            homework.is_hidden = False
            homework.homework_type = HomeworkType.PUBLISHED
            homework.publish_at = None
            homework.save(
                update_fields=["is_hidden", "homework_type", "publish_at", "updated_at"]
            )
            return HomeworkUpdateResult(success=True, homework_id=homework_id)
        except Homework.DoesNotExist:
            return HomeworkUpdateResult(success=False, error="Homework not found")
        except Exception as e:
            record_exception(e)
            return HomeworkUpdateResult(success=False, error=str(e))

    @staticmethod
    def auto_publish_due_scheduled() -> int:
        """Bulk-publish all scheduled homework whose publish_at has passed.

        Updates is_hidden=False, homework_type='published', publish_at=None.
        Returns the count of homeworks published.
        Called lazily on page load — no background worker required.
        """
        from django.utils import timezone
        from .models import Homework, HomeworkType

        try:
            count = Homework.objects.filter(
                homework_type=HomeworkType.SCHEDULED,
                publish_at__lte=timezone.now(),
            ).update(
                is_hidden=False,
                homework_type=HomeworkType.PUBLISHED,
                publish_at=None,
            )
            if count:
                logger.info("Auto-published %d draft homework(s)", count)
            return count
        except Exception as e:
            record_exception(e)
            logger.error("auto_publish_due_scheduled failed: %s", e)
            return 0

    @staticmethod
    @traced
    def get_student_homework_progress(
        student: "Student", homework: "Homework"
    ) -> HomeworkProgressData:
        """
        Get a student's progress on a specific homework assignment.

        Args:
            student: Student object
            homework: Homework object

        Returns:
            HomeworkProgressData with progress information
        """
        # Import here to avoid circular imports
        from conversations.models import Submission, Conversation, SectionAnswer
        from .models import Section as SectionModel

        sections = homework.sections.select_related("solution").order_by("order")
        progress_items: list[SectionData] = []

        for section in sections:
            try:
                if section.section_type == SectionModel.SECTION_TYPE_NON_INTERACTIVE:
                    # Non-interactive: status is based on submitted answers
                    answer_count = SectionAnswer.objects.filter(
                        section=section, user=student.user
                    ).count()
                    if answer_count > 0:
                        status: SectionStatus = SectionStatus.SUBMITTED
                    elif homework.is_overdue:
                        status = SectionStatus.OVERDUE
                    else:
                        status = SectionStatus.NOT_STARTED
                    conversation_id: UUID | None = None
                else:
                    answer_count = 0
                    # Check if student has submitted this section
                    submission = Submission.objects.filter(
                        conversation__user=student.user,
                        conversation__section=section,
                        conversation__is_deleted=False,
                    ).first()

                    if submission:
                        status = SectionStatus.SUBMITTED
                        conversation_id = submission.conversation.id
                    else:
                        # Check if student has started working (has conversations)
                        conversation = Conversation.objects.filter(
                            user=student.user, section=section, is_deleted=False
                        ).first()

                        if conversation:
                            if homework.is_overdue:
                                status = SectionStatus.IN_PROGRESS_OVERDUE
                            else:
                                status = SectionStatus.IN_PROGRESS
                            conversation_id = conversation.id
                        else:
                            if homework.is_overdue:
                                status = SectionStatus.OVERDUE
                            else:
                                status = SectionStatus.NOT_STARTED
                            conversation_id = None
            except Exception as e:
                logger.exception("Error determining section status")
                record_exception(e)
                status = SectionStatus.NOT_STARTED
                conversation_id = None
                answer_count = 0

            # Create progress data for this section with complete section information
            progress_items.append(
                SectionData(
                    id=section.id,
                    title=section.title,
                    content=section.content,
                    order=section.order,
                    solution_content=section.solution.content
                    if section.solution
                    else None,
                    created_at=section.created_at,
                    updated_at=section.updated_at,
                    section_type=section.section_type,
                    status=status,
                    conversation_id=conversation_id,
                    answer_count=answer_count,
                )
            )

        # Create and return the overall progress data
        return HomeworkProgressData(
            homework_id=homework.id, sections_progress=progress_items
        )

    @staticmethod
    @traced
    def get_homework_with_sections(homework_id: UUID) -> HomeworkDetailData | None:
        """
        Get detailed homework data with all its sections.

        Args:
            homework_id: UUID of the homework to retrieve

        Returns:
            HomeworkDetailData if found, None otherwise
        """
        from .models import Homework

        try:
            # Get homework with optimized query using select_related and prefetch_related
            homework = (
                Homework.objects.select_related("created_by", "llm_config")
                .prefetch_related("sections__solution")
                .get(id=homework_id)
            )

            # Prepare sections data
            sections: List[SectionData] = []
            for section in homework.sections.order_by("order"):
                section_data = SectionData(
                    id=section.id,
                    title=section.title,
                    content=section.content,
                    order=section.order,
                    solution_content=section.solution.content
                    if section.solution
                    else None,
                    created_at=section.created_at,
                    updated_at=section.updated_at,
                    section_type=section.section_type,
                )
                sections.append(section_data)

            # Create and return the detailed data
            return HomeworkDetailData(
                id=homework.id,
                title=homework.title,
                description=homework.description,
                due_date=homework.due_date,
                created_by=homework.created_by.id,
                created_at=homework.created_at,
                updated_at=homework.updated_at,
                llm_config=homework.llm_config.id if homework.llm_config else None,
                sections=sections,
            )
        except Homework.DoesNotExist:
            return None
        except Exception:
            return None

    @staticmethod
    @traced
    def get_all_homework_matrix(teacher_id: UUID) -> HomeworkMatrixData | None:
        """
        Get a matrix view of all students and all homeworks created by a teacher.

        Args:
            teacher_id: UUID of the teacher

        Returns:
            HomeworkMatrixData with complete matrix information, or None if error
        """
        from .models import Homework
        from accounts.models import Student, Teacher
        from conversations.models import Conversation, Submission

        try:
            # Get the teacher
            teacher = Teacher.objects.get(id=teacher_id)

            # Get all homeworks created by this teacher (oldest to newest)
            homeworks = (
                Homework.objects.filter(created_by=teacher)
                .order_by("created_at")
                .prefetch_related("sections")
            )

            # Get students enrolled in courses that have any of the teacher's homeworks assigned
            # Homework now has a direct FK to Course
            # Include students from inactive courses to show historical submissions
            enrolled_students = (
                Student.objects.filter(
                    enrolled_courses__homeworks__in=homeworks,
                )
                .select_related("user")
                .order_by("user__first_name", "user__last_name", "user__username")
                .distinct()
            )

            # Prepare homework list for matrix header
            homework_list: list[tuple[UUID, str, datetime]] = [
                (hw.id, hw.title, hw.due_date) for hw in homeworks
            ]

            # Get all conversations for these homeworks (excluding soft-deleted)
            conversations = (
                Conversation.objects.filter(
                    section__homework__in=homeworks, is_deleted=False
                )
                .select_related("user__student_profile", "section__homework")
                .prefetch_related("messages")
            )

            # Get all submissions
            submissions = Submission.objects.filter(
                conversation__section__homework__in=homeworks
            ).select_related("conversation__section__homework")

            # Create maps for quick lookup
            # Map: (student_id, homework_id) -> list of conversations
            student_homework_conversations: dict[
                tuple[UUID, UUID], list[Conversation]
            ] = {}
            # Map: conversation_id -> submission
            submission_map = {sub.conversation.id: sub for sub in submissions}

            # Populate conversation map
            for conv in conversations:
                if not hasattr(conv.user, "student_profile"):
                    continue
                student_id = conv.user.student_profile.id
                homework_id = conv.section.homework.id
                key = (student_id, homework_id)

                if key not in student_homework_conversations:
                    student_homework_conversations[key] = []
                student_homework_conversations[key].append(conv)

            # Build student rows
            student_rows = []
            total_submissions = 0

            for student in enrolled_students:
                homework_cells = []
                student_total_submissions = 0

                for homework in homeworks:
                    # Get conversations for this student-homework pair
                    convs = student_homework_conversations.get(
                        (student.id, homework.id), []
                    )

                    # Count submitted sections
                    submitted_sections = 0
                    total_conversations = len(convs)
                    last_activity = None

                    for conv in convs:
                        if conv.id in submission_map:
                            submitted_sections += 1
                            student_total_submissions += 1

                        # Track last activity
                        if last_activity is None or conv.updated_at > last_activity:
                            last_activity = conv.updated_at

                    # Get total sections for this homework
                    total_sections = homework.section_count

                    # Calculate completion percentage
                    completion_percentage = (
                        round((submitted_sections / total_sections) * 100)
                        if total_sections > 0
                        else 0
                    )

                    # Determine overall status for this homework
                    if submitted_sections == total_sections and total_sections > 0:
                        status = SectionStatus.SUBMITTED
                    elif submitted_sections > 0:
                        if homework.is_overdue:
                            status = SectionStatus.IN_PROGRESS_OVERDUE
                        else:
                            status = SectionStatus.IN_PROGRESS
                    elif total_conversations > 0:
                        if homework.is_overdue:
                            status = SectionStatus.IN_PROGRESS_OVERDUE
                        else:
                            status = SectionStatus.IN_PROGRESS
                    else:
                        if homework.is_overdue:
                            status = SectionStatus.OVERDUE
                        else:
                            status = SectionStatus.NOT_STARTED

                    # Create cell
                    homework_cells.append(
                        HomeworkMatrixCell(
                            homework_id=homework.id,
                            student_id=student.id,
                            status=status,
                            submitted_sections=submitted_sections,
                            total_sections=total_sections,
                            completion_percentage=completion_percentage,
                            last_activity=last_activity,
                            total_conversations=total_conversations,
                        )
                    )

                # Calculate overall completion percentage for student
                total_homeworks = len(homeworks)
                total_sections_all_homeworks = sum(hw.section_count for hw in homeworks)
                overall_completion = (
                    round(
                        (student_total_submissions / total_sections_all_homeworks) * 100
                    )
                    if total_sections_all_homeworks > 0
                    else 0
                )

                # Create student name
                student_name = (
                    f"{student.user.first_name} {student.user.last_name}".strip()
                )
                if not student_name:
                    student_name = student.user.username

                # Create student row
                student_rows.append(
                    StudentMatrixRow(
                        student_id=student.id,
                        student_name=student_name,
                        student_first_name=student.user.first_name,
                        student_last_name=student.user.last_name,
                        student_email=student.user.email,
                        homework_cells=homework_cells,
                        total_submissions=student_total_submissions,
                        total_homeworks=total_homeworks,
                        overall_completion_percentage=overall_completion,
                    )
                )

                total_submissions += student_total_submissions

            return HomeworkMatrixData(
                homeworks=homework_list,
                student_rows=student_rows,
                total_students=len(enrolled_students),
                total_homeworks=len(homeworks),
                total_submissions=total_submissions,
            )

        except Teacher.DoesNotExist:
            return None
        except Exception as e:
            logger.exception("Error getting homework matrix")
            record_exception(e)
            return None

    @staticmethod
    @traced
    def get_course_homework_matrix(
        course_id: UUID,
    ) -> "HomeworkMatrixData | None":
        """
        Get a matrix view of all students and homeworks for a specific course.

        Args:
            course_id: UUID of the course

        Returns:
            HomeworkMatrixData with matrix information for the course, or None if error
        """
        from .models import Homework, Section as SectionModel
        from accounts.models import Student
        from conversations.models import Conversation, Submission, SectionAnswer
        from courses.models import Course

        try:
            course = Course.objects.get(id=course_id)

            homeworks = (
                Homework.objects.filter(course=course)
                .order_by("created_at")
                .prefetch_related("sections")
            )

            enrolled_students = (
                Student.objects.filter(enrolled_courses=course)
                .exclude(user__teacher_assistant_profile__courses=course)
                .select_related("user")
                .order_by("user__first_name", "user__last_name", "user__username")
                .distinct()
            )

            homework_list: list[tuple[UUID, str, datetime]] = [
                (hw.id, hw.title, hw.due_date) for hw in homeworks
            ]

            # Build per-homework section type info
            homework_sections: dict[UUID, list[SectionModel]] = {}
            non_interactive_count: dict[UUID, int] = {}
            for hw in homeworks:
                sections = list(hw.sections.all())
                homework_sections[hw.id] = sections
                non_interactive_count[hw.id] = sum(
                    1
                    for s in sections
                    if s.section_type == SectionModel.SECTION_TYPE_NON_INTERACTIVE
                )

            conversations = (
                Conversation.objects.filter(
                    section__homework__in=homeworks, is_deleted=False
                )
                .select_related("user__student_profile", "section__homework")
                .prefetch_related("messages")
            )

            submissions = Submission.objects.filter(
                conversation__section__homework__in=homeworks
            ).select_related("conversation__section__homework")

            # Get SectionAnswer records for non-interactive sections
            all_homework_sections = SectionModel.objects.filter(homework__in=homeworks)
            section_answers = SectionAnswer.objects.filter(
                section__in=all_homework_sections
            ).select_related("user__student_profile", "section__homework")

            student_homework_conversations: dict[
                tuple[UUID, UUID], list[Conversation]
            ] = {}
            submission_map = {sub.conversation.id: sub for sub in submissions}

            for conv in conversations:
                if not hasattr(conv.user, "student_profile"):
                    continue
                student_id = conv.user.student_profile.id
                homework_id = conv.section.homework.id
                key = (student_id, homework_id)
                if key not in student_homework_conversations:
                    student_homework_conversations[key] = []
                student_homework_conversations[key].append(conv)

            # Group answered non-interactive sections by (student_id, homework_id)
            # Track: count of distinct answered non-interactive sections + latest answer timestamp
            student_homework_answers: dict[tuple[UUID, UUID], set[UUID]] = {}
            student_homework_answer_last_activity: dict[
                tuple[UUID, UUID], datetime
            ] = {}
            for answer in section_answers:
                if not hasattr(answer.user, "student_profile"):
                    continue
                student_id = answer.user.student_profile.id
                homework_id = answer.section.homework.id
                key = (student_id, homework_id)
                if key not in student_homework_answers:
                    student_homework_answers[key] = set()
                    student_homework_answer_last_activity[key] = answer.submitted_at
                student_homework_answers[key].add(answer.section.id)
                if answer.submitted_at > student_homework_answer_last_activity[key]:
                    student_homework_answer_last_activity[key] = answer.submitted_at

            student_rows = []
            total_submissions = 0

            for student in enrolled_students:
                homework_cells = []
                student_total_submissions = 0

                for homework in homeworks:
                    convs = student_homework_conversations.get(
                        (student.id, homework.id), []
                    )

                    total_sections = homework.section_count

                    submitted_conversation_sections = 0
                    total_conversations = len(convs)
                    last_activity = None

                    for conv in convs:
                        if conv.id in submission_map:
                            submitted_conversation_sections += 1
                        if last_activity is None or conv.updated_at > last_activity:
                            last_activity = conv.updated_at

                    # Count answered non-interactive sections
                    answered_section_ids = student_homework_answers.get(
                        (student.id, homework.id), set()
                    )
                    answered_ni_count = len(answered_section_ids)

                    # Check if any non-interactive progress exists (answers without distinct sections)
                    has_ni_progress = answered_ni_count > 0

                    submitted_sections = (
                        submitted_conversation_sections + answered_ni_count
                    )
                    student_total_submissions += (
                        submitted_conversation_sections + answered_ni_count
                    )

                    # Update last_activity with SectionAnswer timestamps
                    answer_last_activity = student_homework_answer_last_activity.get(
                        (student.id, homework.id)
                    )
                    if answer_last_activity and (
                        last_activity is None or answer_last_activity > last_activity
                    ):
                        last_activity = answer_last_activity

                    completion_percentage = (
                        round((submitted_sections / total_sections) * 100)
                        if total_sections > 0
                        else 0
                    )

                    if submitted_sections == total_sections and total_sections > 0:
                        status = SectionStatus.SUBMITTED
                    elif submitted_conversation_sections > 0 or has_ni_progress:
                        if homework.is_overdue:
                            status = SectionStatus.IN_PROGRESS_OVERDUE
                        else:
                            status = SectionStatus.IN_PROGRESS
                    elif total_conversations > 0:
                        if homework.is_overdue:
                            status = SectionStatus.IN_PROGRESS_OVERDUE
                        else:
                            status = SectionStatus.IN_PROGRESS
                    else:
                        if homework.is_overdue:
                            status = SectionStatus.OVERDUE
                        else:
                            status = SectionStatus.NOT_STARTED

                    homework_cells.append(
                        HomeworkMatrixCell(
                            homework_id=homework.id,
                            student_id=student.id,
                            status=status,
                            submitted_sections=submitted_sections,
                            total_sections=total_sections,
                            completion_percentage=completion_percentage,
                            last_activity=last_activity,
                            total_conversations=total_conversations,
                            answer_count=answered_ni_count,
                        )
                    )

                total_homeworks = len(homeworks)
                total_sections_all_homeworks = sum(hw.section_count for hw in homeworks)
                overall_completion = (
                    round(
                        (student_total_submissions / total_sections_all_homeworks) * 100
                    )
                    if total_sections_all_homeworks > 0
                    else 0
                )

                student_name = (
                    f"{student.user.first_name} {student.user.last_name}".strip()
                )
                if not student_name:
                    student_name = student.user.username

                student_rows.append(
                    StudentMatrixRow(
                        student_id=student.id,
                        student_name=student_name,
                        student_first_name=student.user.first_name,
                        student_last_name=student.user.last_name,
                        student_email=student.user.email,
                        homework_cells=homework_cells,
                        total_submissions=student_total_submissions,
                        total_homeworks=total_homeworks,
                        overall_completion_percentage=overall_completion,
                    )
                )

                total_submissions += student_total_submissions

            return HomeworkMatrixData(
                homeworks=homework_list,
                student_rows=student_rows,
                total_students=len(enrolled_students),
                total_homeworks=len(homeworks),
                total_submissions=total_submissions,
            )

        except Course.DoesNotExist:
            return None
        except Exception as e:
            logger.exception("Error getting course homework matrix")
            record_exception(e)
            return None

    @staticmethod
    @traced
    def update_homework(
        homework_id: UUID, data: HomeworkUpdateData
    ) -> HomeworkUpdateResult:
        """
        Update a homework assignment and its sections.

        Args:
            homework_id: UUID of the homework to update
            data: Typed data object containing update information

        Returns:
            HomeworkUpdateResult with operation results
        """
        from .models import Homework, Section, SectionSolution

        try:
            with transaction.atomic():
                # Get the homework
                homework = Homework.objects.get(id=homework_id)

                # Update basic fields if provided
                if data.title is not None:
                    homework.title = data.title
                if data.description is not None:
                    homework.description = data.description
                if data.due_date is not None:
                    homework.due_date = data.due_date
                if data.llm_config is not None:
                    homework.llm_config_id = data.llm_config

                # Save homework changes
                homework.save()

                # Initialize tracking lists for sections
                updated_section_ids: List[UUID] = []
                created_section_ids: List[UUID] = []
                deleted_section_ids: List[UUID] = []

                # Delete sections if requested
                if data.sections_to_delete:
                    for section_id in data.sections_to_delete:
                        try:
                            section = Section.objects.get(
                                id=section_id, homework=homework
                            )
                            section.delete()
                            deleted_section_ids.append(section_id)
                        except Section.DoesNotExist:
                            pass  # Skip if section doesn't exist

                # Free existing order slots before applying final order values. This
                # avoids transient uniqueness conflicts when sections swap positions.
                sections_to_reorder: dict[UUID, Section] = {}
                if data.sections_to_update and (
                    data.sections_to_create
                    or any("order" in update for update in data.sections_to_update)
                ):
                    update_ids = [
                        section_update.get("id")
                        for section_update in data.sections_to_update
                        if section_update.get("id")
                    ]
                    sections_to_reorder = {
                        section.id: section
                        for section in Section.objects.select_for_update().filter(
                            id__in=update_ids,
                            homework=homework,
                        )
                    }
                    for index, section in enumerate(
                        sections_to_reorder.values(), start=1
                    ):
                        section.order = 1000 + index
                        section.save(update_fields=["order", "updated_at"])

                # Create new sections if requested
                if data.sections_to_create:
                    for section_data in data.sections_to_create:
                        # Create section
                        section = Section.objects.create(
                            homework=homework,
                            title=section_data.title,
                            content=section_data.content,
                            order=section_data.order,
                            section_type=section_data.section_type,
                        )

                        # Create solution if provided
                        if section_data.solution:
                            solution = SectionSolution.objects.create(
                                content=section_data.solution
                            )
                            section.solution = solution
                            section.save()

                        created_section_ids.append(section.id)

                # Update existing sections if requested
                if data.sections_to_update:
                    for section_update in data.sections_to_update:
                        try:
                            section = sections_to_reorder.get(
                                section_update.get("id")
                            ) or Section.objects.get(
                                id=section_update.get("id"), homework=homework
                            )

                            # Update section fields
                            if "title" in section_update:
                                section.title = section_update["title"]
                            if "content" in section_update:
                                section.content = section_update["content"]
                            if "order" in section_update:
                                section.order = section_update["order"]
                            if "section_type" in section_update:
                                section.section_type = section_update["section_type"]

                            # Update solution if provided
                            if "solution" in section_update:
                                solution_content = section_update["solution"]
                                if solution_content:
                                    # Create or update solution
                                    if section.solution:
                                        section.solution.content = solution_content
                                        section.solution.save()
                                    else:
                                        solution = SectionSolution.objects.create(
                                            content=solution_content
                                        )
                                        section.solution = solution
                                else:
                                    # Remove solution
                                    if section.solution:
                                        section.solution.delete()
                                        section.solution = None

                            section.save()
                            updated_section_ids.append(section.id)
                        except Section.DoesNotExist:
                            pass  # Skip if section doesn't exist

                # Initialize tracking lists for widgets
                updated_widget_ids: List[UUID] = []
                created_widget_ids: List[UUID] = []
                deleted_widget_ids: List[UUID] = []

                # Process widgets if provided
                if data.widgets_to_delete:
                    from .models import HomeworkProgressWidget

                    for widget_id in data.widgets_to_delete:
                        try:
                            widget = HomeworkProgressWidget.objects.get(
                                id=widget_id, homework=homework
                            )
                            widget.delete()
                            deleted_widget_ids.append(widget_id)
                        except HomeworkProgressWidget.DoesNotExist:
                            pass

                if data.widgets_to_create:
                    from .models import HomeworkProgressWidget

                    for widget_data in data.widgets_to_create:
                        widget = HomeworkProgressWidget.objects.create(
                            homework=homework,
                            pre_prompt=widget_data.get("pre_prompt", ""),
                            post_prompt=widget_data.get("post_prompt", ""),
                            order=widget_data.get("order", 1),
                        )
                        created_widget_ids.append(widget.id)

                if data.widgets_to_update:
                    from .models import HomeworkProgressWidget

                    for widget_update in data.widgets_to_update:
                        try:
                            widget = HomeworkProgressWidget.objects.get(
                                id=widget_update.get("id"), homework=homework
                            )
                            if "pre_prompt" in widget_update:
                                widget.pre_prompt = widget_update["pre_prompt"]
                            if "post_prompt" in widget_update:
                                widget.post_prompt = widget_update["post_prompt"]
                            if "order" in widget_update:
                                widget.order = widget_update["order"]
                            widget.save()
                            updated_widget_ids.append(widget.id)
                        except HomeworkProgressWidget.DoesNotExist:
                            pass

                # Return success result with tracking information
                return HomeworkUpdateResult(
                    success=True,
                    homework_id=homework.id,
                    updated_section_ids=updated_section_ids,
                    created_section_ids=created_section_ids,
                    deleted_section_ids=deleted_section_ids,
                )
        except Homework.DoesNotExist:
            return HomeworkUpdateResult(
                success=False, error=f"Homework with id {homework_id} not found"
            )
        except Exception as e:
            logger.exception("Failed to update homework %s", homework_id)
            record_exception(e)
            return HomeworkUpdateResult(success=False, error=str(e))

    @staticmethod
    @traced
    def delete_homework(homework_id: UUID) -> bool:
        """
        Delete a homework and all related sections.

        Args:
            homework_id: UUID of the homework to delete

        Returns:
            True if deleted successfully, False otherwise
        """
        from .models import Homework

        try:
            homework = Homework.objects.get(id=homework_id)
            homework.delete()  # This will cascade delete all sections and solutions
            return True
        except Homework.DoesNotExist:
            return False
        except Exception as e:
            logger.exception("Error deleting homework %s", homework_id)
            record_exception(e)
            return False

    @staticmethod
    @traced
    def get_homework_submissions(homework_id: UUID) -> HomeworkSubmissionsData | None:
        """
        Get all student submissions for a homework, including students with no interactions.
        Shows section-by-section breakdown with conversations sorted by section order first, then chronologically.

        Args:
            homework_id: UUID of the homework to get submissions for

        Returns:
            HomeworkSubmissionsData with all students and their section-by-section interactions, or None if homework not found
        """
        from .models import Homework, Section as SectionModel
        from accounts.models import Student
        from conversations.models import (
            Conversation,
            Submission,
            PasteEvent,
            SectionAnswer,
        )
        from evaluations.models import ConversationEvaluation

        try:
            # Get the homework with sections ordered by section order
            homework = (
                Homework.objects.select_related("created_by")
                .prefetch_related("sections")
                .get(id=homework_id)
            )

            # Get all sections for this homework, ordered by section order
            homework_sections = list(homework.sections.order_by("order"))

            # Get students enrolled in the course that has this homework assigned
            # Homework now has a direct FK to Course
            # Include students from inactive enrollments to show historical submissions
            enrolled_students = (
                Student.objects.filter(
                    enrolled_courses=homework.course,
                )
                .select_related("user")
                .distinct()
            )

            # Get all conversations for this homework (including soft-deleted ones)
            conversations = (
                Conversation.objects.filter(section__homework=homework)
                .select_related("user__student_profile", "section")
                .prefetch_related("messages")
            )

            # Get all submissions for this homework
            submissions = Submission.objects.filter(
                conversation__section__homework=homework
            ).select_related("conversation")

            # Create a map of conversation_id -> submission for quick lookup
            submission_map = {sub.conversation.id: sub for sub in submissions}

            evaluations = ConversationEvaluation.objects.filter(
                submission__conversation__section__homework=homework
            ).select_related("submission")
            evaluation_map = {
                evaluation.submission.conversation_id: evaluation
                for evaluation in evaluations
            }

            # Get all paste events for conversations in this homework
            paste_events = PasteEvent.objects.filter(
                last_message_before_paste__conversation__section__homework=homework
            ).select_related("last_message_before_paste__conversation")

            # Create a map of conversation_id -> paste event count for quick lookup
            paste_event_count_map: defaultdict[UUID, int] = defaultdict(int)
            for paste_event in paste_events:
                if paste_event.last_message_before_paste:
                    conv_id = paste_event.last_message_before_paste.conversation.id
                    paste_event_count_map[conv_id] += 1

            # Fetch all non-interactive answers for this homework
            section_answers = (
                SectionAnswer.objects.filter(section__homework=homework)
                .select_related("user__student_profile", "section")
                .order_by("-submitted_at")
            )
            # Map: student_profile.id → section_id → [SectionAnswer] (newest-first)
            student_answers_map: dict[UUID, dict[UUID, list]] = {}
            for ans in section_answers:
                sp = getattr(ans.user, "student_profile", None)
                if sp is None:
                    continue
                student_answers_map.setdefault(sp.id, {}).setdefault(
                    ans.section.id, []
                ).append(ans)

            # Group conversations by student and section
            student_section_conversations_map: dict[
                UUID, dict[UUID, list[Conversation]]
            ] = {}
            for conv in conversations:
                student_profile = getattr(conv.user, "student_profile", None)
                if student_profile is None:
                    logger.warning(
                        "Skipping conversation %s: user %s has no student_profile (homework %s)",
                        conv.id,
                        conv.user.id,
                        homework_id,
                    )
                    continue
                student_id = student_profile.id
                section_id = conv.section.id

                if student_id not in student_section_conversations_map:
                    student_section_conversations_map[student_id] = {}
                if section_id not in student_section_conversations_map[student_id]:
                    student_section_conversations_map[student_id][section_id] = []

                student_section_conversations_map[student_id][section_id].append(conv)

            # Create student summaries
            student_summaries = []
            total_submissions = 0
            active_students = 0

            for student in enrolled_students:
                student_conversations = student_section_conversations_map.get(
                    student.id, {}
                )

                # Create section statuses for all sections
                section_statuses = []
                total_conversations = 0
                total_answers = 0
                submitted_count = 0
                sections_started = 0
                missing_sections = 0
                last_activity = None

                for section in homework_sections:
                    if (
                        section.section_type
                        == SectionModel.SECTION_TYPE_NON_INTERACTIVE
                    ):
                        # Non-interactive section: use SectionAnswer instead of conversations
                        section_ans = student_answers_map.get(student.id, {}).get(
                            section.id, []
                        )
                        answer_count = len(section_ans)
                        has_answer = answer_count > 0
                        latest_answer = section_ans[0].answer if has_answer else None
                        latest_answer_date = (
                            section_ans[0].submitted_at if has_answer else None
                        )

                        if has_answer:
                            sections_started += 1
                            total_answers += 1
                            if (
                                last_activity is None
                                or latest_answer_date > last_activity
                            ):
                                last_activity = latest_answer_date
                        else:
                            missing_sections += 1

                        section_statuses.append(
                            StudentSectionStatus(
                                section_id=section.id,
                                section_title=section.title,
                                section_order=section.order,
                                has_conversation=False,
                                conversations=[],
                                is_missing=not has_answer,
                                latest_conversation_date=None,
                                submission_count=0,
                                section_type=section.section_type,
                                answer_count=answer_count,
                                latest_answer=latest_answer,
                                latest_answer_date=latest_answer_date,
                            )
                        )
                    else:
                        section_conversations = student_conversations.get(
                            section.id, []
                        )
                        has_conversation = len(section_conversations) > 0

                        if not has_conversation:
                            missing_sections += 1
                        else:
                            sections_started += 1

                        # Process conversations for this section
                        conversation_data = []
                        section_submissions = 0
                        latest_conversation_date = None

                        for conv in section_conversations:
                            total_conversations += 1

                            # Check if this conversation has a submission
                            submission = submission_map.get(conv.id)
                            is_submitted = submission is not None
                            if is_submitted:
                                section_submissions += 1
                                submitted_count += 1
                                total_submissions += 1

                            # Track latest conversation date for this section
                            if (
                                latest_conversation_date is None
                                or conv.updated_at > latest_conversation_date
                            ):
                                latest_conversation_date = conv.updated_at

                            # Track overall last activity
                            if last_activity is None or conv.updated_at > last_activity:
                                last_activity = conv.updated_at

                            evaluation = evaluation_map.get(conv.id)
                            conversation_data.append(
                                StudentConversationData(
                                    conversation_id=conv.id,
                                    section_title=conv.section.title,
                                    section_order=conv.section.order,
                                    created_at=conv.created_at,
                                    updated_at=conv.updated_at,
                                    message_count=conv.message_count,
                                    is_submitted=is_submitted,
                                    is_deleted=conv.is_deleted,
                                    submission_date=submission.submitted_at
                                    if submission
                                    else None,
                                    paste_event_count=paste_event_count_map.get(
                                        conv.id, 0
                                    ),
                                    evaluation_status=evaluation.status
                                    if evaluation
                                    else None,
                                    evaluation_score=evaluation.score
                                    if evaluation
                                    else None,
                                    evaluation_correctness=evaluation.correctness
                                    if evaluation
                                    else None,
                                    submission_id=submission.id if submission else None,
                                )
                            )

                        # Sort conversations within this section chronologically (newest first)
                        conversation_data.sort(key=lambda x: x.created_at, reverse=True)

                        # Create section status
                        section_statuses.append(
                            StudentSectionStatus(
                                section_id=section.id,
                                section_title=section.title,
                                section_order=section.order,
                                has_conversation=has_conversation,
                                conversations=conversation_data,
                                is_missing=not has_conversation,
                                latest_conversation_date=latest_conversation_date,
                                submission_count=section_submissions,
                                section_type=section.section_type,
                            )
                        )

                # Determine participation status
                has_interactions = total_conversations > 0 or total_answers > 0
                if not has_interactions:
                    participation_status = ParticipationStatus.NO_INTERACTION
                elif submitted_count > 0 or total_answers > 0:
                    participation_status = ParticipationStatus.ACTIVE
                    active_students += 1
                else:
                    participation_status = ParticipationStatus.PARTIAL
                    active_students += 1

                # Get widget progress for this student
                widget_progress_data = None
                if homework.progress_widgets.exists():
                    widget_progress_data = HomeworkService.get_widget_progress(
                        student.user, homework
                    )
                    if widget_progress_data:
                        widget_progress_data = widget_progress_data.widgets

                # Create student summary
                student_name = (
                    f"{student.user.first_name} {student.user.last_name}".strip()
                )
                if not student_name:
                    student_name = student.user.username

                student_summaries.append(
                    StudentSubmissionSummary(
                        student_id=student.id,
                        student_name=student_name,
                        student_username=student.user.username,
                        student_email=student.user.email,
                        has_interactions=has_interactions,
                        section_statuses=section_statuses,
                        total_conversations=total_conversations,
                        submitted_count=submitted_count,
                        sections_started=sections_started,
                        missing_sections=missing_sections,
                        last_activity=last_activity,
                        participation_status=participation_status,
                        widget_progress=widget_progress_data,
                    )
                )

            # Sort students: no_interaction first (with warnings), then by last activity (newest first)
            student_summaries.sort(
                key=lambda s: (
                    s.participation_status
                    != ParticipationStatus.NO_INTERACTION,  # False sorts first
                    -(s.last_activity or datetime.min).timestamp()
                    if s.last_activity
                    else 0,  # Negative for reverse order
                )
            )

            # Calculate statistics
            total_students = len(enrolled_students)
            inactive_students = total_students - active_students
            total_sections = len(homework_sections)

            return HomeworkSubmissionsData(
                homework_id=homework.id,
                homework_title=homework.title,
                homework_due_date=homework.due_date,
                total_sections=total_sections,
                students=student_summaries,
                total_students=total_students,
                active_students=active_students,
                inactive_students=inactive_students,
                total_submissions=total_submissions,
            )

        except Homework.DoesNotExist:
            logger.warning("Homework not found for submissions: %s", homework_id)
            record_exception(
                Homework.DoesNotExist(f"Homework {homework_id} not found"),
                "Homework not found",
            )
            return None
        except Exception as e:
            logger.exception("Failed to load submissions for homework %s", homework_id)
            record_exception(e)
            return None

    @staticmethod
    @traced
    def can_access_sections(user, homework) -> bool:
        """
        Check if all pre-condition widgets are answered for a homework.

        Args:
            user: User object (student)
            homework: Homework object

        Returns:
            True if all pre widgets are answered, False otherwise
        """
        from .models import HomeworkProgressWidget
        from conversations.models import HomeworkProgressWidgetResponse

        widgets = HomeworkProgressWidget.objects.filter(homework=homework).order_by(
            "order"
        )

        if not widgets.exists():
            return True

        for widget in widgets:
            response = HomeworkProgressWidgetResponse.objects.filter(
                user=user, widget=widget
            ).first()
            if not response or response.pre_value is None:
                return False

        return True

    @staticmethod
    @traced
    def can_submit_homework(user, homework) -> bool:
        """
        Check if all post-condition widgets are answered for a homework.

        Args:
            user: User object (student)
            homework: Homework object

        Returns:
            True if all post widgets are answered, False otherwise
        """
        from .models import HomeworkProgressWidget
        from conversations.models import HomeworkProgressWidgetResponse

        widgets = HomeworkProgressWidget.objects.filter(homework=homework).order_by(
            "order"
        )

        if not widgets.exists():
            return True

        for widget in widgets:
            response = HomeworkProgressWidgetResponse.objects.filter(
                user=user, widget=widget
            ).first()
            if not response or response.post_value is None:
                return False

        return True

    @staticmethod
    @traced
    def get_next_unanswered_widget(user, homework):
        """
        Get the next unanswered widget in order (pre first, then post).

        Args:
            user: User object (student)
            homework: Homework object

        Returns:
            WidgetData for next unanswered widget, or None if all answered
        """
        from .models import HomeworkProgressWidget
        from conversations.models import HomeworkProgressWidgetResponse

        widgets = HomeworkProgressWidget.objects.filter(homework=homework).order_by(
            "order"
        )

        if not widgets.exists():
            return None

        for widget in widgets:
            response = HomeworkProgressWidgetResponse.objects.filter(
                user=user, widget=widget
            ).first()

            if not response or response.pre_value is None:
                return WidgetData(
                    id=widget.id,
                    pre_prompt=widget.pre_prompt,
                    post_prompt=widget.post_prompt,
                    order=widget.order,
                    pre_value=None,
                    post_value=None,
                    pre_submitted_at=None,
                    post_submitted_at=None,
                    is_post=False,
                )

        for widget in widgets:
            response = HomeworkProgressWidgetResponse.objects.filter(
                user=user, widget=widget
            ).first()

            if not response or response.post_value is None:
                return WidgetData(
                    id=widget.id,
                    pre_prompt=widget.pre_prompt,
                    post_prompt=widget.post_prompt,
                    order=widget.order,
                    pre_value=response.pre_value if response else None,
                    post_value=None,
                    pre_submitted_at=response.pre_submitted_at if response else None,
                    post_submitted_at=None,
                    is_post=True,
                )

        return None

    @staticmethod
    @traced
    def get_widget_progress(user, homework) -> WidgetProgressData:
        """
        Get all widgets with answered status for a student.

        Args:
            user: User object (student)
            homework: Homework object

        Returns:
            WidgetProgressData with all widgets and their status
        """
        from .models import HomeworkProgressWidget
        from conversations.models import HomeworkProgressWidgetResponse

        widgets = HomeworkProgressWidget.objects.filter(homework=homework).order_by(
            "order"
        )

        widget_data_list = []
        all_pre_answered = True
        all_post_answered = True

        for widget in widgets:
            response = HomeworkProgressWidgetResponse.objects.filter(
                user=user, widget=widget
            ).first()

            pre_answered = response is not None and response.pre_value is not None
            post_answered = response is not None and response.post_value is not None

            if not pre_answered:
                all_pre_answered = False
            if not post_answered:
                all_post_answered = False

            # Determine is_post: if pre is answered but post is not, it's a post widget
            is_post = pre_answered and not post_answered

            pre_val = response.pre_value if response else None
            post_val = response.post_value if response else None
            diff = (
                post_val - pre_val
                if pre_val is not None and post_val is not None
                else None
            )

            widget_data_list.append(
                WidgetData(
                    id=widget.id,
                    pre_prompt=widget.pre_prompt,
                    post_prompt=widget.post_prompt,
                    order=widget.order,
                    pre_value=pre_val,
                    post_value=post_val,
                    pre_submitted_at=response.pre_submitted_at if response else None,
                    post_submitted_at=response.post_submitted_at if response else None,
                    is_post=is_post,
                    difference=diff,
                )
            )

        return WidgetProgressData(
            homework_id=homework.id,
            widgets=widget_data_list,
            all_pre_answered=all_pre_answered,
            all_post_answered=all_post_answered,
        )

    @staticmethod
    @traced
    def save_widget_response(user, widget_id, value_type, value) -> bool:
        """
        Save a widget response (pre or post).

        Args:
            user: User object
            widget_id: UUID of the widget
            value_type: 'pre' or 'post'
            value: int value (0-10)

        Returns:
            True if saved successfully, False otherwise
        """
        from .models import HomeworkProgressWidget
        from conversations.models import HomeworkProgressWidgetResponse

        try:
            widget = HomeworkProgressWidget.objects.get(id=widget_id)

            response, created = HomeworkProgressWidgetResponse.objects.get_or_create(
                user=user, widget=widget
            )

            if value_type == "pre":
                response.pre_value = value
            elif value_type == "post":
                response.post_value = value

            response.save()
            return True
        except HomeworkProgressWidget.DoesNotExist:
            logger.warning("Widget not found: %s", widget_id)
            return False
        except Exception as e:
            logger.exception("Failed to save widget response: %s", e)
            record_exception(e)
            return False
