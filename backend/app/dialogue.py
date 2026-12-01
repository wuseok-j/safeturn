"""판정 보류와 반복 응답에서 성공을 꾸며내지 않는 캐릭터 대사 선택."""
import re


def normalize(text):
    return re.sub(r'[\s.,!?…。！？]', '', text)


def registered_reply(candidates, history):
    """같은 의미의 등록 대사 중 최근에 쓰지 않은 것을 고른다."""
    lines = list(dict.fromkeys(line for line in candidates if line))
    recent = [normalize(m['text']) for m in history if m['role'] == 'character'][-3:]
    for line in lines:
        if normalize(line) not in recent:
            return line
    # 모든 표현이 최근에 나왔어도 마지막 문장을 연달아 반복하지 않는다.
    return min(lines, key=lambda line: max(i for i, text in enumerate(recent) if text == normalize(line))) if lines else ''


def missing_reply(stage, character, history, criterion):
    reply = registered_reply([criterion.get('hint'), *criterion.get('hint_variants', [])], history)
    return reply or assessment_reply(stage, character, history, stage.get('assessment_cue'))


def assessment_reply(stage, character, history, preferred=None):
    """등록된 대사 안에서 최근 재촉의 반복을 피한다. 진행 상태는 바꾸지 않는다."""
    if '존댓말' in character.get('speech_style', ''):
        fallback = ['제가 듣고 있습니다. 조금만 더 말씀해 주세요.', '많이 놀라셨죠. 어떻게 하실 생각인지 말씀해 주세요.', '네, 같이 살펴보죠. 지금은 어떻게 하시겠어요?']
    else:
        fallback = ['응, 듣고 있어. 그래서 어떻게 하자는 거야?', '나도 정신이 없네. 너는 어쩔 생각이야?', '잠깐만, 우리 이제 어떡하지?']
    candidates = [preferred, stage.get('reactions', {}).get('unclear'), *fallback]
    return registered_reply(candidates, history)


def choose_reply(stage, character, text, verdict, suggestion, history, observed):
    recent = [m['text'] for m in history if m['role'] == 'character'][-3:]
    generated = str(suggestion.get('reply') or '').strip()[:300]
    previous = {normalize(reply) for reply in recent}
    if generated and verdict == suggestion.get('verdict') and normalize(generated) not in previous:
        return generated
    if verdict != 'unclear':
        return stage['reactions'][verdict]
    polite = '존댓말' in character.get('speech_style', '')
    teacher = '선생님' in text and any(w in text for w in ('따라', '지시', '안내'))
    if polite:
        ack = '네, 들었습니다. ' if observed else ''
        options = [ack + '그다음엔 어떻게 하실 건가요?',
                   '제가 듣고 있습니다. 조금만 더 말씀해 주세요.',
                   '말씀하신 건 알겠어요. 어떻게 움직이실 생각이세요?',
                   '많이 놀라셨죠. 천천히 말씀해 주세요.']
    else:
        ack = '응, 그렇게 할게. ' if observed else ''
        options = [ack + '그래서 이제 어떻게 할까?',
                   '응, 듣고 있어. 어떻게 하자는 거야?',
                   '잠깐, 무슨 말인지 잘 모르겠어. 다시 말해 줄래?',
                   '나도 좀 불안해. 너는 어쩔 생각이야?']
        if teacher:
            options.insert(0, '선생님 말씀 듣자는 거지? 응, 나도 옆에 있을게. 그럼 우린 어떻게 해?')
            options.insert(1, '응, 선생님 보고 있어. 너는 어디로 움직일 생각이야?')
    return next((reply for reply in options if normalize(reply) not in previous), options[-1])
