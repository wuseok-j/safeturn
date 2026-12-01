"""자연스러운 경로 선택과 설명 가능한 미충족 판정 회귀 검사."""
import os
import tempfile
os.environ['MIA_DB_PATH'] = os.path.join(tempfile.mkdtemp(), 'assessment.db')
os.environ['LLM_PROVIDER'] = 'mock'
import copy
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import harness, rules
from app.main import app
from demo_cases import ANSWERS


class AssessmentTests(unittest.TestCase):
    def setUp(self):
        self.s, _ = harness.create_session('earthquake_school')
        self.s.stage_index = 2
        self.stage = harness.current_stage(self.s)

    def test_screenshot_phrase_satisfies_both_route_items(self):
        for text in ['엘리베이터는위험해 계단으로가자', '엘리베이터 대신 계단으로 가자',
                     '엘리베이터 말고 계단으로 가자', '계단으로 가자. 엘리베이터는 위험해']:
            with self.subTest(text=text):
                self.assertEqual(set(rules.observe(self.stage, text)), {'stairs', 'no_lift'})

    def test_route_advances_without_redundant_stop_phrase(self):
        harness.handle_message(self.s, '엘리베이터는위험해 계단으로가자')
        self.assertEqual(self.s.stage_results[3], 'correct')
        self.assertEqual(self.s.stage_index, 3)
        self.assertEqual(self.s.risk, 0)

    def test_danger_negation_and_questions_do_not_get_free_pass(self):
        for text in ['엘리베이터 위험해? 계단으로 가자?', '엘리베이터 위험해. 계단으로 가지 마',
                     '엘리베이터는 위험해 계단으로 가자. 아니 같이 타자']:
            with self.subTest(text=text):
                self.assertNotIn('no_lift', rules.observe(self.stage, text))

    def test_fire_route_gets_same_interpretation(self):
        fire = harness.SCENARIOS['fire_office']['stages'][1]
        self.assertEqual(set(rules.observe(fire, '엘리베이터는 위험해. 계단으로 가자')), {'stairs', 'stop_lift'})

    def test_missing_action_explanation_preserves_partial_evidence(self):
        for text in ['나는 계단으로 내려갈게', '나는 계단으로 내려갈게', '아직 움직이지 마.']:
            harness.handle_message(self.s, text)
        self.assertEqual(self.s.stage_index, 2)
        self.assertEqual(self.s.turns_in_stage, 0)
        # 이전에 저장된 미충족 단계도 같은 기준으로 설명한다.
        self.s.stage_results[3] = 'failed'
        self.s.status = 'cleared'
        report = harness.build_report(self.s)
        check = report['checks'][2]
        self.assertEqual(check['result'], 'failed')
        self.assertEqual(check['missing_actions'], ['엘리베이터 탑승 제지'])
        self.assertIn('2개 중 1개', check['reason'])
        self.assertEqual(len(check['action_reviews']), 1)
        self.assertIn('위험 행동 판정은 아닙니다', check['action_reviews'][0]['note'])
        self.assertEqual(report['assessment_note'], '')

    def test_risk_limit_has_separate_reason(self):
        self.s.stage_index = 0
        for _ in range(3):
            harness.handle_message(self.s, '복도로 달려가자')
        report = harness.build_report(self.s)
        check = report['checks'][0]
        self.assertEqual(check['reason_code'], 'risk_limit')
        self.assertIn('위험도 +2', check['action_reviews'][0]['note'])

    def test_quake_queue_and_head_protection_work_in_both_orders(self):
        client = TestClient(app)
        for first, second, image, hint in [
            ('줄을 지어 가자', '머리를 보호해', 'partial-queue-first.jpg', '가방'),
            ('머리를 보호해', '차례를 지켜 가자', 'partial-head-first.jpg', '앞에 애들'),
        ]:
            with self.subTest(first=first):
                start = client.post('/sessions', json={'scenario_id': 'earthquake_school'}).json()
                path = f"/sessions/{start['session_id']}"
                initial = client.post(f'{path}/messages', json={'text': ANSWERS['earthquake_school'][0]}).json()
                self.assertIn('가방은 의자에', initial['messages'][-1]['text'])
                self.assertIn('선생님이 잠깐 기다리', initial['messages'][-1]['text'])
                unclear = client.post(f'{path}/messages', json={'text': '물을 마시자'}).json()
                self.assertEqual(unclear['scenes'], [])
                self.assertIn('가루 떨어진다', unclear['messages'][-1]['text'])
                partial = client.post(f'{path}/messages', json={'text': first}).json()
                self.assertEqual(partial['stage'], 2)
                self.assertEqual(partial['action_scene']['image'], f'earthquake_school/{image}')
                self.assertIn(hint, partial['messages'][-1]['text'])
                repeated = client.post(f'{path}/messages', json={'text': first}).json()
                self.assertEqual(repeated['scenes'], [])
                self.assertIn(hint, repeated['messages'][-1]['text'])
                harness.SESSIONS.pop(start['session_id'])
                self.assertEqual(client.get(path).json()['scenes'][-1]['image'], f'earthquake_school/{image}')
                completed = client.post(f'{path}/messages', json={'text': second}).json()
                self.assertEqual((completed['stage'], completed['risk']), (3, 0))

    def test_question_only_cannot_reveal_answers_or_change_the_scene(self):
        with patch('app.ai.judge_action') as judge:
            question = harness.handle_message(self.s, '엘리베이터 타도 돼?')
            judge.assert_not_called()
        self.assertEqual([m['role'] for m in question], ['user', 'character'])
        self.assertTrue(question[-1]['text'])
        self.assertNotIn('계단', question[-1]['text'])
        self.assertEqual(self.s.timeline, [])
        harness.handle_message(self.s, '몇 층이야? 엘리베이터 타지 말고 계단으로 가자')
        self.assertEqual((self.s.stage_index, self.s.risk), (3, 0))

    def test_quake_boarding_choice_and_typo_end_play_with_saved_image(self):
        client = TestClient(app)
        for text in ['그냥 엘리베이터 타자.', '엘리베티어 타자.', '엘리베이터에 들어가서 탔어.']:
            with self.subTest(text=text):
                start = client.post('/sessions', json={'scenario_id': 'earthquake_school'}).json()
                path = f"/sessions/{start['session_id']}"
                for answer in ANSWERS['earthquake_school'][:2]:
                    client.post(f'{path}/messages', json={'text': answer})
                self.assertEqual(client.get(f'{path}/report').status_code, 400)
                turn = client.post(f'{path}/messages', json={'text': text}).json()
                self.assertEqual(turn['status'], 'failed')
                self.assertEqual(turn['action_scene']['image'], 'earthquake_school/outcome-school-lift.jpg')
                harness.SESSIONS.pop(start['session_id'])
                self.assertEqual(client.get(path).json()['scenes'][-1]['image'], turn['action_scene']['image'])
                report = client.get(f'{path}/report').json()
                self.assertIn('층 사이에서 멈췄다', report['termination_reason'])
                check = report['checks'][2]
                self.assertEqual((check['first_choice'], check['reason_code']), (text, 'immediate_failure'))
                self.assertTrue(check['correct_reason'])

    def test_quake_collision_undoes_queue_membership_only(self):
        self.s.stage_index = 1
        harness.handle_message(self.s, '머리를 보호해')
        harness.handle_message(self.s, '친구를 밀고 먼저 가자')
        self.assertEqual(set(self.s.evidence[2]), {'head'})
        harness.handle_message(self.s, '줄을 지어 가자')
        self.assertEqual(self.s.stage_results[2], 'correct')
        self.s.status = 'cleared'
        check = harness.build_report(self.s)['checks'][1]
        self.assertEqual(check['first_choice'], '머리를 보호해')
        self.assertTrue(check['recovered'])

    def test_quake_schoolyard_destination_is_an_observed_action(self):
        stage = self.s.scenario['stages'][3]
        for text in ['운동장으로 이동하자', '운동장으로 가자', '운동장 쪽으로 대피할게']:
            with self.subTest(text=text):
                self.assertEqual(rules.observe(stage, text), ['distance'])
        for text in ['운동장', '운동장으로 이동하지 말자', '운동장으로 이동해도 돼?',
                     '건물에서 떨어진 운동장으로 가지 말자',
                     '운동장 옆 담장 아래에서 기다리자']:
            with self.subTest(text=text):
                self.assertNotIn('distance', rules.observe(stage, text))

    def test_quake_schoolyard_destination_can_finish_existing_play(self):
        client = TestClient(app)
        scenario = copy.deepcopy(harness.SCENARIOS['earthquake_school'])
        distance = scenario['stages'][3]['rubric'][0]
        distance.pop('concept', None)
        with patch.dict(harness.SCENARIOS, {'earthquake_school': scenario}):
            start = client.post('/sessions', json={'scenario_id': 'earthquake_school'}).json()
        path = f"/sessions/{start['session_id']}"
        for answer in ANSWERS['earthquake_school'][:3]:
            client.post(f'{path}/messages', json={'text': answer})
        harness.SESSIONS.pop(start['session_id'])
        turn = client.post(f'{path}/messages', json={'text': '운동장으로 이동하자'}).json()
        self.assertEqual(turn['stage'], 4)
        self.assertEqual(turn['confirmed_actions'], [distance['label']])
        self.assertIn('가방', turn['messages'][-1]['text'])
        turn = client.post(f'{path}/messages', json={'text': '머리를 보호해'}).json()
        self.assertEqual((turn['stage'], turn['risk']), (5, 0))

    def test_legacy_report_is_explained_without_regrading_or_ai_call(self):
        self.s.status = 'cleared'
        old = copy.deepcopy(harness.build_report(self.s))
        old.pop('assessment_version')
        self.s.report = old
        before = old['passed']
        with patch('app.ai.evaluate') as ai:
            result = harness.build_report(self.s)
        ai.assert_not_called()
        self.assertEqual(result['passed'], before)
        self.assertIn('이전 판정 기준', result['assessment_note'])


if __name__ == '__main__':
    unittest.main()
