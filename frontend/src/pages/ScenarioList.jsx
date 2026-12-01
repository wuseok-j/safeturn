import { useEffect, useState } from "react";
import { activePlay, api } from "../api.js";
import ScenarioCover from "../components/ScenarioCover.jsx";

export default function ScenarioList({ onSelect, onResume }) {
  const [scenarios, setScenarios] = useState(null);
  const [error, setError] = useState("");
  const [active, setActive] = useState(activePlay.load());   // 진행 중이던 플레이 (이어하기)

  const load = () => {
    setError("");
    api.listScenarios().then(setScenarios).catch((e) => setError(e.message));
  };
  useEffect(load, []);

  return (
    <main className="page catalog">
      <header className="catalog-heading">
        <h1>재난 대응 훈련</h1>
        <p>상황을 선택하고 현장에서 할 행동을 직접 결정해 보세요.</p>
      </header>

      {active && (
        <div className="resume-banner">
          <div>
            <span>진행 중인 훈련</span>
            <b>{active.scenario.title}</b>
          </div>
          <div className="resume-actions">
            <button className="primary" onClick={() => onResume({
              ...active, scenario: { ...scenarios?.find(sc => sc.id === active.scenario.id), ...active.scenario },
            })}>이어하기</button>
            <button className="ghost" onClick={() => { activePlay.clear(); setActive(null); }}>닫기</button>
          </div>
        </div>
      )}

      {error && (
        <div className="error-box">
          {error} <button onClick={load}>다시 시도</button>
        </div>
      )}
      {!scenarios && !error && <p className="muted">시나리오를 불러오는 중…</p>}

      <div className="card-grid">
        {scenarios?.map((sc) => (
          <article key={sc.id} className="scenario-card" data-category={sc.category}>
            <ScenarioCover scenario={sc} />
            <div className="card-body">
              <ul className="meta card-meta">
                <li className="category-label">{sc.category}</li>
                <li>{sc.total_stages}단계</li>
                {sc.estimated_minutes && <li>약 {sc.estimated_minutes}분</li>}
              </ul>
              <h2>{sc.title}</h2>
              <p>{sc.summary}</p>
              <button className="card-open" onClick={() => onSelect(sc)}>임무 확인하기 <span aria-hidden="true">↗</span></button>
            </div>
          </article>
        ))}
      </div>
    </main>
  );
}
