"""M6 stub: every user is enrolled in the same sample course. Never calls P3."""

from app.domain.types import Principal

STUB_COURSE_IDS = frozenset({"JAVA-FS-01"})


class StubP3Client:
    def enrolled_course_ids(self, principal: Principal) -> set[str]:
        return set(STUB_COURSE_IDS)
