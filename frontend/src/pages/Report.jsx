import { useEffect, useState } from "react";
import { api } from "../api.js";

const RESULT = {
  correct: "통과",
  failed: "보완 필요",
  not_reached: "도달 못 함",
};

export default function Report({ sessionId, onRetry, onHome }) {
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");

  const load = () => {
    setError("");
    api.getReport(sessionId).then(setReport).catch((e) => setError(e.message));
  };
  useEffect(load, [sessionId]);

  if (error) {
    return (
      <main className="page">
        <div className="error-box">{error} <button onClick={load}>다시 시도</button></div>
      </main>
    );
  }
  if (!report) return <main className="page"><p className="muted">리포트를 만드는 중…</p></main>;

  const cleared = report.status === "cleared";
  return (
    <main className="page report">
      <section className={`report-head ${report.status}`}>
        <p className="report-status">{cleared ? "훈련 완료" : "훈련 중단"}</p>
        <h1>{report.scenario_title} 결과</h1>
        <dl className="report-metrics">
          <div><dt>단계 통과</dt><dd className="score"><strong>{report.passed}</strong><span> / {report.total}</span></dd></div>
          <div><dt>최종 위험도</dt><dd><strong>{Math.min(report.risk, report.max_risk)}</strong><span> / {report.max_risk}</span></dd></div>
        </dl>
        {report.termination_reason && <p className="report-termination"><b>즉시 종료 사유</b> · {report.termination_reason}</p>}
      </section>

      {report.assessment_note && <p className="assessment-note" role="note">{report.assessment_note}</p>}
      {!!report.review_points?.length && <section className="review-focus"><h2 className="section-title">다시 살펴볼 장면</h2>
        <p>{report.review_points.join(" · ")}</p>
      </section>}
      {!!report.timeline?.length && <>
        <h2 className="section-title">선택 기록</h2>
        <ol className="decision-timeline">{report.timeline.map((event, i) => <li key={i} className={event.verdict}>
          <small>{event.stage}단계 · {event.title}</small><blockquote>{event.action}</blockquote>
          <p>{event.outcome} <span>위험도 {event.risk_before} → {event.risk_after}</span></p>
        </li>)}</ol>
      </>}
      <h2 className="section-title">단계별 복기</h2>
      <ol className="checks">
        {report.checks.map((c) => (
          <li key={c.id} className={`check ${c.result}`}>
            <div className="check-head">
              <div>
                <div className="check-stage">{c.stage}단계 · {c.stage_title}</div>
                <div className="check-criterion">{c.criterion}</div>
              </div>
              <span className="check-label">{RESULT[c.result]}</span>
            </div>
            {c.reason && <div className={`check-reason ${c.result}`}><b>{c.result === 'correct' ? '통과 이유' : c.result === 'not_reached' ? '평가하지 않은 이유' : '보완이 필요한 이유'}</b><p>{c.reason}</p>
              {c.result === 'failed' && !!c.missing_actions?.length && <><b>다음에 추가할 행동</b><ul>{c.missing_actions.map(label => <li key={label}>{label}</li>)}</ul></>}
            </div>}
            {!!c.evidence?.length && <ul className="evidence-list">{c.evidence.map(item => <li key={item.id}>
              <strong>{item.met ? "✓ 확인한 행동" : "! 확인하지 못한 행동"} · {item.label}</strong>
              {item.quote && <blockquote>{item.quote}</blockquote>}
              {item.sources.map(source => <a key={source.url} title={source.name} href={source.url} target="_blank" rel="noreferrer">행동 기준 근거 보기 ↗</a>)}
            </li>)}</ul>}
            <div className="action-evidence">
              <b>내 판단 기록 · {c.attempts || 0}회</b>
              {c.recovered && <p><b>스스로 바로잡음</b> · 위험 행동 이후 필요한 행동을 확인했습니다.</p>}
              {c.action_reviews?.length ? c.action_reviews.map((action, i) => <div className={`action-review ${action.verdict}`} key={i}><blockquote>{action.text}</blockquote><p>{i === 0 && c.first_choice && <b>첫 선택 · </b>}{action.note}</p></div>)
                : c.user_actions?.length ? c.user_actions.map((text, i) => <blockquote key={i}>{text}</blockquote>) : <p>평가할 발언이 없습니다.</p>}
            </div>
            <p className="check-answer"><b>올바른 행동</b> {c.correct_action}</p>
            {c.correct_reason && <p className="assessment-reason">{c.correct_reason}</p>}
            {c.comment && <details className="ai-reference"><summary>{report.feedback_source === 'ai' ? 'AI 참고 코멘트' : '기본 코멘트'} 보기</summary><p className="check-comment">{c.comment}</p></details>}
          </li>
        ))}
      </ol>

      {report.sources.length > 0 && (
        <p className="sources">
          행동 기준 출처:{" "}
          {report.sources.map((s, i) => (
            <span key={s.url}>
              {i > 0 && ", "}
              <a href={s.url} target="_blank" rel="noreferrer">{s.name}</a>
            </span>
          ))}
        </p>
      )}
      <p className="report-note">이 결과는 훈련 중 입력한 행동을 평가한 기록입니다.</p>

      <div className="actions">
        <button className="primary" onClick={onRetry}>다시 도전</button>
        <button onClick={onHome}>다른 시나리오</button>
      </div>
    </main>
  );
}
