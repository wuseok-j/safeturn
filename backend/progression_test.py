"""세 시나리오의 일상 표현으로 실제 단계가 진행되는지 검증한다. 실제 AI/개발 DB 미사용."""
import os
import tempfile
os.environ['MIA_DB_PATH'] = os.path.join(tempfile.mkdtemp(), 'progression.db')
os.environ['LLM_PROVIDER'] = 'mock'
import unittest
import copy
from fastapi.testclient import TestClient
from app import harness, rules
from app.main import app

ANSWERS = {
    'earthquake_school': [
        ['책상 밑으로 들어가서 책상 다리 꽉 붙잡자', '책상 아래로 가서 웅크리고 다리를 잡자'],
        ['가방을 머리 위에 올리고 줄 서서 선생님 따라가자', '가방으로 머리를 덮고 선생님 말씀대로 줄 서자', '머리를 보호하고 선생님 말씀대로 가자'],
        ['엘리베이터에서 계단으로 내려가자', '계단으로 내려가자', '엘리베이터 타지 말고 계단으로 가자', '계단으로 내려가 줘', '계단으로 가줘'],
        ['운동장으로 가서 가방을 머리 위에 올리자', '머리를 가리고 운동장으로 이동하자'],
        ['학교 안내방송에 귀 기울이고 기다리자', '선생님 말씀을 듣고 방송을 확인하자'],
    ],
    'fire_office': [
        ['주변 사람들에게 화재를 알릴게. 119로 전화하자', '불났어! 비상벨을 누를게', '다들 대피해! 119로 전화하자'],
        ['엘리베이터에서 계단으로 내려가자', '계단으로 내려가자', '엘리베이터는 안 타고 계단으로 가자', '계단으로 내려가'],
        ['허리를 굽히고 코와 입을 옷으로 덮자', '몸을 숙이고 소매로 입을 가리자'],
        ['문에 손등을 대볼게', '손등으로 손잡이가 뜨거운지 확인하자', '손등으로 살짝 대볼게'],
        ['7층 탕비실에서 불났어요. 지훈아 다시 들어가지 말자', '노트북은 포기하자. 7층 탕비실에서 불났어요'],
    ],
    'elevator_apartment': [
        ['문은 건드리지 말고 비상버튼을 누를게', '문 벌리지 말고 인터폰 눌러서 알리자'],
        ['119에 전화하고 승강기 번호 읽어 줄게', '119에 신고할게. 엘리베이터 번호 말할게'],
        ['난간 붙들고 기다릴게', '손잡이를 잡고 대기할게'],
        ['대원님 말씀대로 나가자', '구조대 안내에 맞춰 나가자'],
        ['다시는 안 탈게. 계단으로 올라가자', '관리사무소에 물어보고 기다릴게'],
    ],
}

PARTS = {
    'earthquake_school': {
        0: ('책상 아래로 들어가자', '책상 다리를 꽉 잡자'),
        1: ('줄에 합류하자', '머리를 가리자'),
        2: ('나는 계단으로 내려갈게', '엘리베이터 타지 말자'),
        3: ('운동장으로 이동하자', '가방을 머리 위에 올리자'),
    },
    'fire_office': {
        0: ('불이야!', '119에 신고할게'),
        1: ('나는 계단으로 내려갈게', '엘리베이터 타지 말자'),
        2: ('자세를 낮추자', '소매로 입을 가리자'),
        4: ('7층 탕비실에서 불났어요', '다시 들어가지 말자'),
    },
    'elevator_apartment': {
        0: ('문 건드리지 말자', '인터폰 누를게'),
        1: ('119에 전화할게', '번호 읽어 줄게'),
        2: ('손잡이 잡을게', '기다릴게'),
    },
}


class ProgressionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_every_stage_accepts_everyday_complete_actions(self):
        for sid, stages in ANSWERS.items():
            for index, variants in enumerate(stages):
                for text in variants:
                    with self.subTest(scenario=sid, stage=index + 1, text=text):
                        session, _ = harness.create_session(sid)
                        self.addCleanup(harness.SESSIONS.pop, session.id, None)
                        session.stage_index = index
                        response = self.client.post(f'/sessions/{session.id}/messages', json={'text': text})
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(session.stage_results.get(index + 1), 'correct', response.json()['messages'])
                        self.assertEqual(session.risk, 0)
                        self.assertEqual(session.stage_index, min(index + 1, 4))

    def test_stairs_choice_does_not_accept_negation_question_or_abandoning_friend(self):
        for sid, index in [('earthquake_school', 2), ('fire_office', 1)]:
            stage = harness.SCENARIOS[sid]['stages'][index]
            stop = 'no_lift' if sid == 'earthquake_school' else 'stop_lift'
            for text in ['계단으로 내려가도 돼?', '계단으로 내려가지 말자', '계단으로 안 가자',
                         '나는 계단으로 갈게', '나는 계단으로 가고 너는 엘리베이터 타자']:
                with self.subTest(scenario=sid, text=text):
                    self.assertNotIn(stop, rules.observe(stage, text))

    def test_all_compound_stages_keep_progress_and_vary_only_the_missing_hint(self):
        for sid, stages in PARTS.items():
            for index, pair in stages.items():
                for first, second in [pair, tuple(reversed(pair))]:
                    with self.subTest(scenario=sid, stage=index + 1, first=first):
                        session, _ = harness.create_session(sid)
                        self.addCleanup(harness.SESSIONS.pop, session.id, None)
                        session.stage_index = index
                        path = f'/sessions/{session.id}/messages'
                        replies = []
                        for _ in range(4):
                            turn = self.client.post(path, json={'text': first}).json()
                            replies.append(turn['messages'][-1]['text'])
                            self.assertEqual(turn['stage'], index + 1)
                            self.assertEqual(turn['risk'], 0)
                            self.assertEqual(len(turn['confirmed_actions']), 1)
                        self.assertTrue(all(a != b for a, b in zip(replies, replies[1:])), replies)
                        self.assertEqual(len(session.timeline), 1, '이미 확인한 행동을 중복 평가하지 않음')
                        turn = self.client.post(path, json={'text': second}).json()
                        self.assertEqual(session.stage_results[index + 1], 'correct')
                        self.assertEqual(turn['risk'], 0)

    def test_route_fix_applies_to_existing_scenario_snapshots(self):
        for sid, index in [('earthquake_school', 2), ('fire_office', 1)]:
            session, _ = harness.create_session(sid)
            self.addCleanup(harness.SESSIONS.pop, session.id, None)
            session.scenario = copy.deepcopy(session.scenario)
            session.stage_index = index
            stage = harness.current_stage(session)
            for item in stage['rubric']: item.pop('concept', None)
            self.client.post(f'/sessions/{session.id}/messages', json={'text': '엘리베이터에서 계단으로 내려가자'})
            self.assertEqual(session.stage_results[index + 1], 'correct')

    def test_expanded_expressions_still_reject_negation_and_questions(self):
        cases = [
            ('earthquake_school', 0, 'shelter', ['책상 아래로 가지 마', '책상 아래로 안 가자']),
            ('earthquake_school', 1, 'head', ['가방을 머리 위에 올리지 마', '가방을 머리 위에 올려도 돼?']),
            ('fire_office', 2, 'low', ['허리를 굽히지 마', '허리를 굽혀도 될까']),
            ('fire_office', 2, 'cover', ['코와 입을 옷으로 덮지 마', '코와 입을 옷으로 덮을까?']),
            ('fire_office', 3, 'temperature', ['문에 손등을 대보지 마', '문에 손등을 대봐도 돼?']),
            ('elevator_apartment', 0, 'call', ['인터폰 안 누를게', '비상버튼을 누를까?']),
            ('elevator_apartment', 2, 'wait', ['손잡이 잡고 기다리지 마', '잡고 대기해도 돼?']),
            ('elevator_apartment', 3, 'follow', ['대원님 말씀대로 하지 마', '구조대 안내에 맞춰 나가도 돼?']),
        ]
        for sid, index, item, texts in cases:
            for text in texts:
                with self.subTest(scenario=sid, text=text):
                    self.assertNotIn(item, rules.observe(harness.SCENARIOS[sid]['stages'][index], text))


if __name__ == '__main__':
    unittest.main()
