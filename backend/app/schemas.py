"""프론트와 주고받는 데이터 형식. 바꿀 때는 docs/api-spec.md 도 같이 수정한다."""
from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


class Character(BaseModel):
    name: str
    role: str
    image: Optional[str] = None
    introduction: str = ""
    quote: str = ""


class ScenarioSummary(BaseModel):
    """시나리오 카드. 정답 정보는 들어 있지 않다."""
    id: str
    title: str
    summary: str
    category: str
    thumbnail: Optional[str] = None
    estimated_minutes: Optional[int] = None
    total_stages: int
    assessment_mode: bool = False
    characters: list[Character]
    briefing: dict = Field(default_factory=dict)


class StartRequest(BaseModel):
    scenario_id: str = Field(..., max_length=50)


class MessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=300)
    request_id: Optional[str] = Field(default=None, min_length=8, max_length=64, pattern=r'^[a-zA-Z0-9_-]+$')
    expected_stage: Optional[int] = Field(default=None, ge=1, le=100)

    @field_validator('text')
    @classmethod
    def nonblank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('내용을 입력해 주세요.')
        return value


class Message(BaseModel):
    role: Literal["narrator", "character", "user", "system"]
    name: str
    text: str


class ActionScene(BaseModel):
    image: str
    description: str
    message_count: int = 0
    kind: Literal['action', 'outcome', 'partial'] = 'action'


class SceneEvent(BaseModel):
    message_index: int  # 이 장면 앞에 표시하는 누적 메시지 수
    kind: Literal['stage', 'action', 'outcome', 'partial', 'cleared']
    title: str
    image: Optional[str] = None
    description: str
    caption: str
    portrait: Optional[str] = None
    integrated: bool = False


class Turn(BaseModel):
    """한 턴의 결과: 새로 보여줄 메시지들 + 현재 상태."""
    session_id: str
    messages: list[Message]
    message_offset: Optional[int] = None  # 새 메시지 앞에 이미 저장된 대화 수
    stage: int            # 현재 단계 번호 (1부터)
    stage_title: str
    situation: str = ""
    speaker: str = ""
    speaker_image: Optional[str] = None
    total_stages: int
    risk: int
    max_risk: int
    image: Optional[str] = None
    image_includes_speaker: bool = False
    action_scene: Optional[ActionScene] = None
    scenes: list[SceneEvent] = Field(default_factory=list)
    status: Literal["playing", "cleared", "failed"]
    conditions: list[str] = Field(default_factory=list)
    attempts_left: int = 3
    stage_mistakes: int = 0
    confirmed_actions: list[str] = Field(default_factory=list)


class Source(BaseModel):
    name: str
    url: str


class Evidence(BaseModel):
    id: str
    label: str
    met: bool
    quote: str
    sources: list[Source]


class Decision(BaseModel):
    stage: int
    title: str
    action: str
    verdict: Literal["correct", "wrong", "unclear"]
    risk_before: int
    risk_after: int
    outcome: str


class CheckResult(BaseModel):
    id: str
    stage: int
    stage_title: str
    criterion: str
    result: Literal["correct", "failed", "not_reached"]
    correct_action: str
    correct_reason: str = ''
    comment: str
    user_actions: list[str] = Field(default_factory=list)
    attempts: int = 0
    evidence: list[Evidence] = Field(default_factory=list)
    reason: str = ''
    reason_code: str = ''
    missing_actions: list[str] = Field(default_factory=list)
    action_reviews: list[dict] = Field(default_factory=list)
    first_choice: str = ''
    recovered: bool = False


class Report(BaseModel):
    session_id: str
    scenario_title: str
    status: Literal["cleared", "failed"]
    risk: int
    max_risk: int
    passed: int
    total: int
    summary: str
    checks: list[CheckResult]
    sources: list[Source]
    timeline: list[Decision] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    review_points: list[str] = Field(default_factory=list)
    feedback_source: Literal['ai', 'basic'] = 'basic'
    assessment_version: int = 1
    assessment_note: str = ''
    termination_reason: str = ''
