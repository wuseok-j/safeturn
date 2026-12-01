"""하네스: 시나리오 진행 상태는 모델이 아니라 서버가 쥔다.

모델(ai.py)이 하는 일은 딱 두 가지:
  ① 캐릭터가 할 말   ② 이용자 행동 판정 '제안' (correct / wrong / unclear)
서버(이 파일)가 하는 일:
  현재 단계, 위험도, 단계별 시도 횟수, 다음 단계 이동, 종료 여부 — 전부 시나리오 JSON 규칙으로 결정.
그래서 모델이 "다음 단계로 넘겨줘" 같은 말에 속아도 진행은 조작되지 않는다.

한 턴의 흐름 (handle_message):
  이용자 입력 → [safety 필터] → [ai.judge_action] → [서버 검증: 형식·키워드 가드]
  → [서버 규칙: 위험도/시도 횟수/단계 이동] → 화면에 보낼 메시지 목록
"""
from __future__ import annotations

import json
import logging
import os
import uuid
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import ai, db, safety, rules, dialogue, report_explanations

SCENARIO_DIR = Path(__file__).resolve().parents[2] / "data" / "scenarios"

LEGACY_ATTEMPTS_PER_STAGE = 3  # 기존 API의 attempts_left 계산에만 사용한다.
MAX_HISTORY_MESSAGES = 16
VERDICTS = {"correct", "wrong", "unclear"}
MAX_REPLY_CHARS = 300     # 모델 대사가 너무 길면 자른다.
INTERACTION_IMAGES = {
    'knock': 'interactions/action-knock.jpg',
    'light': 'interactions/action-light.jpg',
    'touch': 'interactions/action-hands.jpg',
}

# 키워드 가드: 모델이 correct 라고 해도, 이용자 입력에 그 단계의 행동 키워드가 하나도 없으면 인정하지 않는다.
# → 모델이 속아서 correct 를 내도 진행이 조작되지 않는 2차 안전장치.
# 단점: 키워드에 없는 표현으로 맞게 말하면 인정이 안 될 수 있음 → 시나리오 keywords 를 넉넉히 적는다.
KEYWORD_GUARD = True


def load_scenarios() -> dict[str, dict]:
    scenarios = {}
    for path in sorted(SCENARIO_DIR.glob("*.json")):
        s = json.loads(path.read_text(encoding="utf-8"))
        scenarios[s["id"]] = s
    return scenarios


SCENARIOS: dict[str, dict] = load_scenarios()


@dataclass
class Session:
    id: str
    scenario: dict
    stage_index: int = 0
    risk: int = 0
    turns_in_stage: int = 0                    # 현재 단계의 위험 행동 횟수 (기존 DB 필드)
    free_turns_in_stage: int = 0                # 판단 기록에 포함되지 않은 대화 수
    status: str = "playing"                    # playing | cleared | failed
    stage_results: dict[int, str] = field(default_factory=dict)   # {단계번호: "correct" | "failed"}
    transcript: list[dict] = field(default_factory=list)          # {stage, role, name, text}
    blocked_count: int = 0                      # 안전 필터에 걸린 횟수 (리포트·로그용)
    actions: dict[int, list[str]] = field(default_factory=dict)
    evidence: dict[int, dict[str, str]] = field(default_factory=dict)
    conditions: dict[str, str] = field(default_factory=dict)
    timeline: list[dict] = field(default_factory=list)
    report: dict | None = None                  # 한 번 만든 리포트는 저장해서 재사용 (AI 재호출 방지)
    processed_requests: dict = field(default_factory=dict)
    scene_history: list[dict] = field(default_factory=list)
    termination_reason: str = ""
    # DB 저장 위치 표시 (저장 안 함): 지난번까지 저장한 대화·판단 개수 → 다음엔 그 뒤만 추가
    saved_messages: int = field(default=0, repr=False)
    saved_decisions: int = field(default=0, repr=False)


# 진행 중인 세션은 메모리에 두고(빠름), 매 턴 끝에 DB(db.py)에도 저장한다.
# 메모리에 없으면(서버 재시작 등) get_session 이 DB에서 불러온다.
SESSIONS: dict[str, Session] = {}
log = logging.getLogger("mia.harness")
_locks = {}
_locks_guard = threading.Lock()


@contextmanager
def session_guard(session_id):
    # 로컬 단일 서버에서 같은 세션의 발언·복원·리포트 요청을 직렬화한다.
    with _locks_guard:
        lock = _locks.setdefault(session_id, threading.RLock())
    with lock:
        yield


# ---------- 조회 도우미 ----------

def current_stage(s: Session) -> dict:
    base = s.scenario["stages"][s.stage_index]
    for variant in base.get("variants", []):
        when = variant["when"]
        if s.conditions.get(when["key"]) == when["value"]:
            return {**base, **{k: v for k, v in variant.items() if k != "when"}}
    return base


def character(s: Session, char_id: str) -> dict:
    return next(c for c in s.scenario["characters"] if c["id"] == char_id)


def public_scenario(sc: dict) -> dict:
    """이용자 화면에 보내도 되는 정보만. 정답(correct_action·keywords)은 절대 내보내지 않는다."""
    return {
        "id": sc["id"], "title": sc["title"], "summary": sc["summary"],
        "category": sc["category"], "thumbnail": sc.get("thumbnail"),
        "estimated_minutes": sc.get("estimated_minutes"),
        "total_stages": len(sc["stages"]),
        "assessment_mode": sc.get("assessment_mode", False),
        "briefing": sc.get("briefing", {}),
        "characters": [{"name": c["name"], "role": c["role"], "image": c.get("image"),
                        "introduction": c.get("introduction") or "", "quote": c.get("quote") or ""}
                       for c in sc["characters"]],
    }


# ---------- 진행 ----------

def create_session(scenario_id: str, *, persist_result: bool = True) -> tuple[Session, list[dict]]:
    sc = SCENARIOS[scenario_id]
    s = Session(id=uuid.uuid4().hex[:12], scenario=sc)
    SESSIONS[s.id] = s
    out = _enter_stage(s)
    if persist_result:
        persist(s)
    return s, out


def get_session(session_id: str) -> Session | None:
    """메모리 → 없으면 DB에서 불러온다 (새로고침·서버 재시작 후 이어하기). 없거나 만료면 None."""
    s = SESSIONS.get(session_id)
    if s:
        try:
            if s.status == 'playing' and db.session_expired(session_id):
                SESSIONS.pop(session_id, None)
                return None
        except Exception:
            log.warning('[db] 만료 확인 실패: 메모리 세션 사용')
        return s
    try:
        data = db.load_session(session_id)
    except Exception:
        log.exception("[db] 세션 불러오기 실패")
        return None
    if not data:
        return None
    state = data["state"]
    number = data['scenario']['stages'][data['stage_index']]['stage']
    mistakes = sum(event['stage'] == number and event['verdict'] == 'wrong' for event in data['decisions'])
    s = Session(
        id=data["id"], scenario=data["scenario"], stage_index=data["stage_index"], risk=data["risk"],
        turns_in_stage=mistakes, free_turns_in_stage=data["free_turns"], status=data["status"],
        blocked_count=data["blocked_count"],
        # JSON 은 dict 키가 글자로 저장되므로 단계 번호를 다시 숫자로
        stage_results={int(k): v for k, v in state.get("stage_results", {}).items()},
        actions={int(k): v for k, v in state.get("actions", {}).items()},
        evidence={int(k): v for k, v in state.get("evidence", {}).items()},
        conditions=state.get("conditions", {}),
        processed_requests=state.get('processed_requests', {}),
        scene_history=state.get('scene_history', []),
        termination_reason=state.get('termination_reason', ''),
        transcript=data["messages"], timeline=data["decisions"], report=data["report"],
        saved_messages=len(data["messages"]), saved_decisions=len(data["decisions"]),
    )
    SESSIONS[s.id] = s
    return s


def persist(s: Session) -> None:
    """DB 저장. 실패해도 플레이는 계속된다 (로그만 남김)."""
    try:
        s.saved_messages, s.saved_decisions = db.save_session(s, s.saved_messages, s.saved_decisions)
    except Exception:
        log.exception("[db] 세션 저장 실패")


def handle_message(s: Session, text: str, persist_result: bool = True) -> list[dict]:
    """이용자 한 마디를 처리하고, 화면에 보여줄 메시지 목록을 돌려준다. 끝나면 DB에 저장한다."""
    out = _handle_message(s, text)
    if persist_result:
        persist(s)
    return out


def _log_ai_call(s: Session, suggestion, ok: bool) -> None:
    """AI 호출 1번을 기록한다 (토큰·응답 시간) → 운영자 통계와 1판 비용 계산의 근거."""
    sug = suggestion if isinstance(suggestion, dict) else {}
    reason = str(sug.get("reason", ""))
    model = sug.get("model") or ("mock" if reason.startswith("mock") else os.getenv("LLM_MODEL_FAST", "unknown"))
    try:
        db.log_llm_call(s.id, s.scenario["id"], "judge", model, sug.get("usage"), sug.get("latency_ms"),
                        "ok" if ok else "fallback")
    except Exception:
        log.exception("[db] AI 호출 기록 실패")


def _handle_message(s: Session, text: str) -> list[dict]:
    if s.status != "playing":
        return []
    st = current_stage(s)
    ch = character(s, st["character_id"])
    out: list[dict] = []
    _say(s, out, "user", "나", text)

    # 1) 서버 안전 필터 — 걸리면 AI를 부르지 않는다. 단계·위험도·시도 횟수도 그대로.
    flag = safety.check(text)
    if flag:
        s.blocked_count += 1
        _say(s, out, "system", "안내", safety.REDIRECT[flag])
        return out

    # 2) 등록된 위험 행동은 서버가 실행하고 그 결과를 먼저 보여준다.
    danger = rules.danger_outcome(st, text)
    if danger is not None:
        _apply_danger(s, st, ch, text, danger, out)
        return out

    # 3) 확인된 일부 행동을 먼저 실행하고, 남은 행동으로 이어 간다.
    number = st['stage']
    observed = rules.observe(st, text)
    evidence = s.evidence.get(number, {})
    fresh = [key for key in observed if key not in evidence]
    missing = [item for item in st.get('rubric', []) if item['id'] not in evidence and item['id'] not in observed]
    if fresh and missing:
        _apply_partial(s, st, ch, text, fresh, missing, out)
        return out

    if s.scenario.get('assessment_mode'):
        if fresh:
            s.evidence.setdefault(number, {}).update(dict.fromkeys(fresh, text))
            s.actions.setdefault(number, []).append(text)
            _say(s, out, 'character', ch['name'], st['reactions']['correct'])
            _complete_stage(s, st, text, out)
        else:
            choice = rules.has_choice(text)
            reply = _assessment_prompt(ch)
            if observed or choice:
                remaining_hint = missing[0].get('hint') if evidence and missing else None
                reply = remaining_hint or st.get('assessment_cue') or reply
            _say(s, out, 'character', ch['name'], reply)
            if choice and text not in s.actions.get(number, []) and not observed:
                s.actions.setdefault(number, []).append(text)
                _record(s, st, text, 'unclear', s.risk, '장면에서 확인된 변화가 없습니다.')
            else:
                s.free_turns_in_stage += 1
        return out

    # 4) 나머지 입력의 캐릭터 대사 및 판정 제안
    history = [t for t in s.transcript if t["stage"] == st["stage"]
               and not (t["role"] == "user" and safety.check(t["text"]))][-MAX_HISTORY_MESSAGES:]
    suggestion = ai.judge_action(s.scenario, _ai_context(s, st, text), ch, text, history)
    failed = (not isinstance(suggestion, dict) or suggestion.get("reason") == "fallback"
              or suggestion.get("verdict") not in VERDICTS or not isinstance(suggestion.get("reply"), str))
    _log_ai_call(s, suggestion, not failed)
    if failed:
        # API 장애를 이용자의 판단 실패로 계산하지 않는다.
        notice = {
            'quota': '현재 이용 요청이 많아 응답을 받을 수 없습니다. 잠시 기다린 뒤 다시 입력해 주세요.',
            'configuration': 'AI 연결 설정을 확인하지 못했습니다. 운영자에게 연결 상태를 확인해 주세요.',
            'network': '연결이 지연되어 응답을 확인하지 못했습니다. 잠시 후 다시 말해 주세요.',
            'blocked': '이번 발언의 응답을 생성하지 못했습니다. 상황에 맞는 다른 표현으로 말해 주세요.',
        }.get(suggestion.get('error_code') if isinstance(suggestion, dict) else None, '응답을 확인하지 못했습니다. 잠시 후 다시 말해 주세요.')
        _say(s, out, "system", "안내", notice + ' 위험 행동 횟수와 위험도는 유지됩니다.')
        return out

    # 5) 필수 행동은 서버가 확인한다.
    verdict = "correct" if suggestion['verdict'] == 'correct' else 'unclear'
    if verdict == "correct" and KEYWORD_GUARD and not _has_keyword(rules.action_text(text), st["keywords"]):
        verdict = "unclear"
    before_risk = s.risk
    evidence = s.evidence.setdefault(number, {})
    if st.get("rubric"):
        for item_id in observed:
            evidence.setdefault(item_id, text)
        verdict = "correct" if all(item["id"] in evidence for item in st["rubric"]) else "unclear"
    interaction = suggestion.get('interaction')
    interaction = interaction.strip()[:MAX_REPLY_CHARS] if isinstance(interaction, str) else ''
    if (verdict != 'unclear' or suggestion.get('intent') != 'action'
            or not rules.action_text(text) or safety.check(interaction)):
        interaction = ''
    if interaction:
        visual = suggestion.get('interaction_visual')
        image = INTERACTION_IMAGES.get(visual) if isinstance(visual, str) else None
        _say(s, out, 'narrator', '행동 결과', interaction)
        out[-1]['outcome_image'] = image or st.get('image')
    reply = suggestion['reply'].strip()[:MAX_REPLY_CHARS] if interaction else ''
    if reply and safety.check(reply):
        suggestion = {**suggestion, 'reply': ''}
        reply = ''
    if not reply:
        reply = dialogue.choose_reply(st, ch, text, verdict, suggestion, history, observed)
    _say(s, out, "character", ch["name"], reply)

    # 6) 확인한 행동과 현장에서 일어난 시도를 판단 기록에 남긴다.
    actions = s.actions.setdefault(st["stage"], [])
    if verdict == "unclear" and not observed and not interaction:
        s.free_turns_in_stage += 1
        return out
    actions.append(text)

    if verdict == "correct":
        _complete_stage(s, st, text, out)
        return out

    _record(s, st, text, verdict, before_risk, interaction or "행동 추가 확인 필요")
    return out


def _complete_stage(s: Session, st: dict, text: str, out: list[dict]) -> None:
    s.stage_results[st["stage"]] = "correct"
    _record(s, st, text, "correct", s.risk, "단계 행동 확인")
    _record_success_condition(s, st, out)
    out.extend(_go_next(s, st["next_if_correct"]))


def _assessment_prompt(ch: dict) -> str:
    if '존댓말' in ch.get('speech_style', ''):
        return '지금 하실 행동을 말씀해 주시겠습니까?'
    return '지금 네가 할 행동을 말해 줄래?'


def partial_progress(s: Session, st: dict) -> tuple[list[str], dict]:
    if s.status != 'playing':
        return [], {}
    confirmed = [item for item in st.get('rubric', []) if item['id'] in s.evidence.get(st['stage'], {})]
    by_id = {item['id']: item for item in confirmed}
    order = s.evidence.get(st['stage'], {})
    scene = next((by_id[key]['partial_scene'] for key in reversed(order)
                  if key in by_id and by_id[key].get('partial_scene')), {})
    return [item['label'] for item in confirmed], scene


def _apply_partial(s: Session, st: dict, ch: dict, text: str, fresh: list[str], missing: list[dict], out: list[dict]) -> None:
    number = st['stage']
    s.evidence.setdefault(number, {}).update(dict.fromkeys(fresh, text))
    s.actions.setdefault(number, []).append(text)
    labels, scene = partial_progress(s, st)
    assessment = s.scenario.get('assessment_mode')
    if assessment:
        scene = next((item['partial_scene'] for item in reversed(st['rubric'])
                      if item['id'] in fresh and item.get('partial_scene')), {})
    description = scene.get('situation') or f'지금까지 확인한 행동 · {" · ".join(labels)}'
    _say(s, out, 'narrator', '행동 확인', description)
    out[-1]['outcome_image'] = scene.get('image') or st.get('image')
    out[-1]['scene_kind'] = 'partial'
    polite = '존댓말' in ch.get('speech_style', '')
    fallback = '말씀하신 대로 했습니다. 이어서 무엇을 확인할까요?' if polite else '말한 대로 했어. 지금 상황에서 뭘 더 살펴볼까?'
    if assessment:
        reply = missing[0].get('hint') or scene.get('cue') or st.get('assessment_cue') or _assessment_prompt(ch)
    else:
        reply = missing[0].get('hint') or fallback
    _say(s, out, 'character', ch['name'], reply)
    _record(s, st, text, 'unclear', s.risk, description)


def _apply_danger(s: Session, st: dict, ch: dict, text: str, danger: dict, out: list[dict]) -> None:
    before_risk = s.risk
    if st.get('rubric'):
        if s.scenario.get('assessment_mode'):
            evidence = s.evidence.get(st['stage'], {})
            for key in danger.get('invalidates', []):
                evidence.pop(key, None)
        else:
            s.evidence[st['stage']] = {}
    s.actions.setdefault(st['stage'], []).append(text)
    s.turns_in_stage += 1
    terminal = danger.get('terminal', False)
    limit = s.scenario['max_risk']
    s.risk = limit if terminal else min(limit, s.risk + danger['risk_delta'])
    _say(s, out, 'narrator', '상황', danger['narration'])
    out[-1]['outcome_image'] = danger.get('image') or st.get('image')
    reply = danger.get('reply') or (_assessment_prompt(ch) if s.scenario.get('assessment_mode') else st['reactions']['wrong'])
    _say(s, out, 'character', ch['name'], reply)
    _record(s, st, text, 'wrong', before_risk, danger['narration'])
    if terminal or s.risk >= limit:
        s.stage_results[st['stage']] = 'failed'
        s.status = 'failed'
        s.termination_reason = danger['narration'] if terminal else ''
        _say(s, out, 'system', '결과', '이 선택으로 플레이가 종료됐습니다. 리포트에서 결과를 확인하세요.' if terminal
             else '누적된 위험으로 더 진행하기 어려워 구조대가 개입했습니다. 리포트에서 어떤 일이 있었는지 돌아보세요.')


def _record(s: Session, st: dict, text: str, verdict: str, before: int, outcome: str) -> None:
    s.timeline.append({"stage": st["stage"], "title": st["title"], "action": text,
                       "verdict": verdict, "risk_before": before, "risk_after": s.risk,
                       "outcome": outcome})


def _record_success_condition(s: Session, st: dict, out: list[dict]) -> None:
    effect = st.get("consequence")
    if effect:
        s.conditions[effect["key"]] = "success"
        _say(s, out, "narrator", "선택의 결과", effect["success"])


def public_conditions(s: Session) -> list[str]:
    return [st["consequence"]["success_label" if s.conditions[st["consequence"]["key"]] == "success" else "missed_label"]
            for st in s.scenario["stages"] if st.get("consequence", {}).get("key") in s.conditions]


def _go_next(s: Session, next_stage: int | None) -> list[dict]:
    if next_stage is None:
        s.status = "cleared"
        out: list[dict] = []
        _say(s, out, "system", "결과", "플레이를 마쳤습니다. 리포트에서 선택한 행동과 그 결과를 살펴보세요.")
        return out
    s.stage_index = next(i for i, x in enumerate(s.scenario["stages"]) if x["stage"] == next_stage)
    s.turns_in_stage = 0
    s.free_turns_in_stage = 0
    return _enter_stage(s)


def _ai_context(s: Session, st: dict, user_text: str = '') -> dict:
    """AI에게 넘길 현재 단계 정보. 진행 결정에는 쓰지 않고, 자연스러운 대사를 위한 재료만 준다.

    - world_facts: 질문에 일관되게 답하기 위한 상황 정보 (시나리오 공통 + 이 단계)
    - confirmed/missing_actions: 이번 단계에서 이미 확인된 행동과 아직 남은 행동
      → 일부만 맞았을 때 AI가 고정 문장 대신 자연스럽게 재촉한다. (정답을 직접 말하지는 않게 프롬프트로 제한)
    - story_so_far: 지난 단계에서 일어난 일 → 대화가 단계마다 끊기지 않게
    """
    done = s.evidence.get(st["stage"], {})
    _, partial = partial_progress(s, st)
    last_danger = next((event['outcome'] for event in reversed(s.timeline)
                        if event['stage'] == st['stage'] and event['verdict'] == 'wrong'), '')
    rubric = st.get("rubric", [])
    observed = set(rules.observe(st, user_text))
    combined = set(done) | observed
    preview = 'correct' if rubric and all(item['id'] in combined for item in rubric) else 'unclear'
    story = []
    for prev in s.scenario["stages"][:s.stage_index]:
        result = s.stage_results.get(prev["stage"])
        story.append(f'{prev["stage"]}단계 「{prev["title"]}」: '
                     + ("이용자가 직접 해냄" if result == "correct" else "이용자가 놓쳐서 다른 사람의 도움을 받음"))
    return {
        **st,
        'situation': partial.get('situation') or st['situation'],
        "world_state": dict(s.conditions),
        "world_facts": list(s.scenario.get("role_doc", {}).get("world_facts", [])) + list(st.get("facts", [])),
        "confirmed_actions": [item["label"] for item in rubric if item["id"] in done],
        "missing_actions": [item["label"] for item in rubric if item["id"] not in done],
        'observed_this_turn': [item['label'] for item in rubric if item['id'] in observed],
        'missing_after_turn': [item['label'] for item in rubric if item['id'] not in combined],
        'server_preview': preview,
        'previous_danger_outcome': last_danger,
        "story_so_far": story,
    }


def _enter_stage(s: Session) -> list[dict]:
    st = current_stage(s)
    ch = character(s, st["character_id"])
    out: list[dict] = []
    _say(s, out, "narrator", "상황", st["situation"])
    _say(s, out, "character", ch["name"], st["opening_line"])
    return out


def _has_keyword(text: str, keywords: list[str]) -> bool:
    t = rules.normalize("".join(text.split()))
    return any(rules.normalize("".join(k.split())) in t for k in keywords)


def _say(s: Session, out: list[dict], role: str, name: str, text: str) -> None:
    msg = {"role": role, "name": name, "text": text}
    out.append(msg)
    s.transcript.append({"stage": current_stage(s)["stage"], **msg})


# ---------- 리포트 ----------

def build_report(s: Session) -> dict:
    """통과/실패는 서버 기록(stage_results)으로 정한다. AI는 코멘트와 총평 문장만 쓴다."""
    if s.report:
        return report_explanations.enrich(s.report)
    sc = s.scenario
    results = {st["stage"]: s.stage_results.get(st["stage"], "not_reached") for st in sc["stages"]}
    evaluated = [{"role": "user", "stage": stage, "text": text}
                 for stage, actions in s.actions.items() for text in actions]
    ai_text = ai.evaluate(sc, results, evaluated)
    try:
        db.log_llm_call(s.id, sc['id'], 'evaluate', ai_text.get('model', 'mock'), ai_text.get('usage'),
                        ai_text.get('latency_ms'), 'fallback' if ai_text.get('reason') == 'fallback' else 'ok')
    except Exception:
        log.exception('[db] 리포트 호출 기록 실패')
    comments = ai_text.get("comments", {}) if isinstance(ai_text.get("comments"), dict) else {}

    checks = []
    for ev in sc["evaluation"]:
        st = next(x for x in sc["stages"] if x["stage"] == ev["stage"])
        checks.append({
            "id": ev["id"],
            "stage": ev["stage"],
            "stage_title": st["title"],
            "criterion": ev["criterion"],
            "result": results[ev["stage"]],          # correct | failed | not_reached
            "correct_action": st["correct_action"],  # 리포트에서는 정답 공개 (학습용)
            "correct_reason": st.get("correct_reason", ""),
            "comment": str(comments.get(ev["id"], ""))[:MAX_REPLY_CHARS],
            "user_actions": s.actions.get(ev["stage"], []),
            "attempts": len(s.actions.get(ev["stage"], [])),
            "evidence": [{"id": item["id"], "label": item["label"],
                          "met": item["id"] in s.evidence.get(st["stage"], {}),
                          "quote": s.evidence.get(st["stage"], {}).get(item["id"], ""),
                          "sources": [{"name": sc["sources"][i]["name"], "url": sc["sources"][i]["url"]}
                                      for i in item.get("source_indices", [])]}
                         for item in st.get("rubric", [])],
        })

    s.report = {
        "session_id": s.id,
        "scenario_title": sc["title"],
        "status": s.status,
        "termination_reason": s.termination_reason,
        "risk": s.risk,
        "max_risk": sc["max_risk"],
        "passed": sum(c["result"] == "correct" for c in checks),
        "total": len(checks),
        "summary": f"{len(checks)}단계 중 {sum(c['result'] == 'correct' for c in checks)}단계의 행동 기준을 확인했습니다. "
                   + ("아래 미확인 항목을 기준으로 다시 연습해 보세요." if any(c['result'] != 'correct' for c in checks)
                      else "다음에는 같은 상황을 다른 표현으로 설명하며 연습해 보세요."),
        "feedback_source": ai_text.get('feedback_source', 'basic'),
        'assessment_version': report_explanations.CURRENT_VERSION,
        "timeline": s.timeline,
        "conditions": public_conditions(s),
        "review_points": [c["stage_title"] for c in checks if c["result"] != "correct"],
        "checks": checks,
        "sources": [{"name": x["name"], "url": x["url"]} for x in sc.get("sources", [])],
    }
    report_explanations.enrich(s.report)
    try:
        db.save_report(s.id, s.report)   # 다시 열거나 서버가 재시작돼도 AI를 또 부르지 않게
    except Exception:
        log.exception("[db] 리포트 저장 실패")
    return s.report
