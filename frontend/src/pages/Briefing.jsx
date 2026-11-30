import { useState } from "react";
import ScenarioCover from "../components/ScenarioCover.jsx";
import { sceneAsset } from "../ui.js";

export default function Briefing({ scenario, onStart, onBack }) {
  return (
    <main className="page briefing">
      <div className="briefing-back"><button className="ghost" onClick={onBack}>← 목록</button></div>
      <section className="briefing-lead" data-category={scenario.category}>
        <ScenarioCover scenario={scenario} />
        <div className="briefing-copy">
          <ul className="meta card-meta">
            <li className="category-label">{scenario.category}</li>
            <li>{scenario.total_stages}단계</li>
            {scenario.estimated_minutes && <li>약 {scenario.estimated_minutes}분</li>}
          </ul>
          <h1>{scenario.title}</h1>
          {scenario.briefing?.role && <p className="briefing-role">{scenario.briefing.role}</p>}
          <p className="briefing-mission">{scenario.briefing?.mission || scenario.summary}</p>
          <button className="primary" onClick={onStart}>준비 완료 <span aria-hidden="true">→</span></button>
        </div>
      </section>
      <section className="briefing-cast">
        <h2 className="section-title">함께할 인물</h2>
        <div className="character-grid">{scenario.characters.map(c => <CharacterCard key={c.name} character={c} />)}</div>
      </section>
      <section className="briefing-instructions">
        <h2 className="section-title">플레이 방법</h2>
        <ol className="instructions">
          <li>상황과 대사를 보고, 지금 할 행동을 구체적으로 입력하세요. 여러 번에 나눠 답할 수 있습니다.</li>
          <li>위험한 선택은 위험도를 높이며 결과에 따라 훈련이 종료될 수 있습니다.</li>
          <li>종료 리포트에서 내 선택과 적절한 대응을 비교할 수 있습니다.</li>
        </ol>
      </section>
    </main>
  );
}

function CharacterCard({ character: c }) {
  const [broken, setBroken] = useState(false);
  return <article className="character-card">
    <div className="character-art">{c.image && !broken
      ? <img src={sceneAsset(c.image)} alt="" onError={() => setBroken(true)} />
      : <span className="character-initial" aria-hidden="true">{c.name.slice(0, 1)}</span>}</div>
    <div className="character-copy"><span className="character-role">{c.role}</span><h3>{c.name}</h3>
      {c.quote && <blockquote>“{c.quote}”</blockquote>}
      <p>{c.introduction || `${c.name}도 당신과 같은 현장에 있습니다. 상대의 말에 귀 기울이고, 지금의 판단을 함께 나누어 보세요.`}</p>
    </div>
  </article>;
}
