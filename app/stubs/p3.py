"""M6 stub: every user has the courses of P3's demo user learner1. Never calls P3."""

from app.domain.types import Principal

# Course ids from P3's demo data, as in sample_docs/manifest.json.
JAVA_COURSE_ID = "00000000-0000-4000-8100-000000000001"
REACT_COURSE_ID = "00000000-0000-4000-8100-000000000002"
DATABASE_COURSE_ID = "00000000-0000-4000-8100-000000000003"
PYTHON_COURSE_ID = "00000000-0000-4000-8100-000000000004"  # learner2 has it, learner1 doesn't

STUB_COURSE_IDS = frozenset({JAVA_COURSE_ID, REACT_COURSE_ID, DATABASE_COURSE_ID})


class StubP3Client:
    def enrolled_course_ids(self, principal: Principal) -> set[str]:
        return set(STUB_COURSE_IDS)
