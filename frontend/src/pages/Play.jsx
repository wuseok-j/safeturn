import { useEffect, useRef, useState } from "react";
import { activePlay, api } from "../api.js";
import { riskLevel, sceneAsset } from "../ui.js";
import { useImmersion } from "../immersion.js";

const MAX_LEN = 300;
const ACTION_HOLD_MS = 3000;
const OUTCOME_HOLD_MS = 1800;

async function prepareImage(path) {
  if (!path) return false;
  const image = new Image();
  image.src = sceneAsset(path);
  let timer;
  try {
    return await Promise.race([
      image.decode().then(() => true, () => false),
      new Promise(resolve => { timer = window.setTimeout(() => resolve(false), 900); }),
    ]);
  } finally {
    window.clearTimeout(timer);
  }
}

// adminToken 이 있으면 운영자 미리 플레이 (작성 중 시나리오도 시작 가능)
// resumeId 가 있으면 새로 시작하지 않고 서버 DB에 저장된 플레이를 이어서 한다
export default function Play({ scenario, onFinish, onExit, adminToken, resumeId, runtimeLabel }) {
  const [turn, setTurn] = useState(null);        // 마지막으로 받은 Turn (상태값: 단계·위험도·status)
  const [messages, setMessages] = useState([]);  // 지금까지의 채팅 전체
  const [scenes, setScenes] = useState([]);
  const [pending, setPending] = useState("");    // 서버 응답을 기다리는 내 말
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const [showingCut, setShowingCut] = useState(false);
  const started = useRef(false);
  const chatBox = useRef(null);
  const sceneCard = useRef(null);
  const lastScene = useRef(null);
  const inFlight = useRef(false);
  const lastAttempt = useRef(null);
  const inputBox = useRef(null);
  const immersion = useImmersion(scenario, turn);
  const { ambience } = immersion;
  const riskRatio = turn?.max_risk ? Math.min(1, turn.risk / turn.max_risk) : 0;
  const ended = turn && turn.status !== "playing";
  const currentScene = scenes.at(-1);

  // 화면이 열리면 플레이 시작 (개발 모드에서 두 번 실행되는 것을 막기 위해 ref 사용)
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    start();
  }, []);

  // 장면이 바뀌면 이미지부터 보여주고, 일반 대화는 최신 메시지로 이동한다.
  useEffect(() => {
    const box = chatBox.current;
    if (!box) return;
    const scene = sceneCard.current;
    const changedScene = scene && currentScene !== lastScene.current;
    const top = changedScene
      ? box.scrollTop + scene.getBoundingClientRect().top - box.getBoundingClientRect().top - 12
      : box.scrollHeight;
    lastScene.current = currentScene;
    box.scrollTo({ top, behavior: changedScene || immersion.reduced ? "instant" : "smooth" });
  }, [messages, pending, error, currentScene, immersion.reduced]);

  // AI 답이 오면(입력창이 다시 켜지면) 커서를 입력창에 자동으로 둔다. 클릭 없이 바로 이어서 칠 수 있게.
  useEffect(() => {
    if (turn?.status === "playing" && !pending) inputBox.current?.focus({ preventScroll: true });
  }, [turn, pending]);

  async function start(fresh = false) {
    setError("");
    try {
      const t = resumeId && !fresh
        ? await api.resumeSession(resumeId)
        : await api.startSession(scenario.id, adminToken);
      setTurn(t);
      setMessages(t.messages);
      setScenes(t.scenes);
      remember(t);
    } catch (e) {
      started.current = false;
      if (resumeId && !fresh) activePlay.clear();   // 만료·삭제된 플레이는 잊는다
      setError(e.message);
    }
  }

  // 진행 중이면 이 브라우저에 기억(이어하기용), 끝났으면 지운다. 운영자 미리 플레이는 기억하지 않는다.
  function remember(t) {
    if (adminToken) return;
    if (t.status === "playing") activePlay.save(t.session_id, scenario);
    else activePlay.clear();
  }

  async function syncSession() {
    const latest = await api.resumeSession(turn.session_id);
    setTurn(latest);
    setMessages(latest.messages);
    setScenes(latest.scenes);
    remember(latest);
  }

  async function send(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text || inFlight.current || turn?.status !== "playing") return;
    inFlight.current = true;
    const attempt = lastAttempt.current?.text === text ? lastAttempt.current
      : { text, id: crypto.randomUUID(), stage: turn.stage };
    lastAttempt.current = attempt;
    setPending(text);
    setInput("");
    setError("");
    try {
      const t = await api.sendMessage(turn.session_id, text, attempt.id, attempt.stage);
      if (t.message_offset != null && t.message_offset !== messages.length) {
        await syncSession();
        lastAttempt.current = null;
        return;
      }
      let remainingMessages = t.messages;
      let remainingScenes = t.scenes;
      if (t.image !== turn.image) void prepareImage(t.image);
      if (t.action_scene && remainingScenes.length && await prepareImage(t.action_scene.image)) {
        const shown = t.action_scene.message_count;
        const [cut, ...followingScenes] = remainingScenes;
        setMessages(prev => [...prev, ...t.messages.slice(0, shown)]);
        remainingMessages = t.messages.slice(shown);
        setScenes(prev => [...prev, cut]);
        remainingScenes = followingScenes;
        setShowingCut(true);
        const hold = t.action_scene.kind === "action" ? ACTION_HOLD_MS : OUTCOME_HOLD_MS;
        await new Promise(resolve => window.setTimeout(resolve, hold));
        setShowingCut(false);
      }
      setTurn(t);
      setMessages(prev => [...prev, ...remainingMessages]);
      if (remainingScenes.length) setScenes(prev => [...prev, ...remainingScenes]);
      remember(t);
      lastAttempt.current = null;
    } catch (err) {
      setInput(text); // 실패하면 쓴 문장을 되돌려 놓는다
      setError(err.message);
      if (err.status === 409 || err.status === 400) {
        try {
          await syncSession();
          lastAttempt.current = null;
        } catch { /* 기존 오류 안내 유지 */ }
      }
    } finally {
      setPending("");
      inFlight.current = false;
    }
  }

  const thread = [];
  const portraits = new Map((scenario.characters || []).map(character => [character.name, character.image]));
  let messageIndex = 0;
  for (const scene of scenes) {
    while (messageIndex < scene.message_index) {
      const message = messages[messageIndex];
      thread.push(<Bubble key={messageIndex} m={message} portrait={portraits.get(message.name)} />);
      messageIndex += 1;
    }
    const current = scene === currentScene;
    const narrations = [messages[messageIndex - 1], messages[messageIndex]];
    const described = narrations.some(m => m?.role === "narrator" && m.text === scene.description);
    thread.push(
      <div key={`${scene.message_index}-${scene.kind}`} className={`scene-card${current ? " is-current" : ""}`}
        data-scene-history-kind={scene.kind} ref={current ? sceneCard : null}>
        <h2 className="scene-heading">{scene.title}</h2>
        <div className={`scene risk-${current ? riskLevel(turn.risk, turn.max_risk) : "low"}`}>
          <SceneFrame frame={scene} category={scenario.category} current={current} />
          {current && <div className="scene-smoke" aria-hidden="true"><i /><i /><i /></div>}
          {current && <div className="scene-particles" aria-hidden="true"><i /><i /><i /><i /><i /><i /></div>}
        </div>
        {!described && <p className="scene-description">{scene.description}</p>}
        {current && !showingCut && !!turn.confirmed_actions?.length && <p className="scene-progress">확인한 행동 · {turn.confirmed_actions.join(" · ")}</p>}
      </div>
    );
  }
  for (; messageIndex < messages.length; messageIndex += 1) {
    const message = messages[messageIndex];
    thread.push(<Bubble key={messageIndex} m={message} portrait={portraits.get(message.name)} />);
  }

  return (
    <main className={`play immersive-play theme-${ambience.theme} phase-${ambience.phase} ${immersion.effects ? "effects-on" : "effects-off"} ${immersion.visualActive ? "effects-active" : ""} ${immersion.reduced ? "motion-reduced" : ""}`}
      data-risk={riskLevel(turn?.risk || 0, turn?.max_risk || 1)}
      data-soundscape={ambience.sound || "silent"}
      style={{ "--danger-opacity": turn?.status === "playing" ? riskRatio * 0.42 : 0, "--smoke-opacity": ambience.smoke }}>
      <div className="immersion-veil" aria-hidden="true" />
      <header className="play-status">
        <button className="ghost play-back" onClick={onExit} disabled={!!pending}>← 목록</button>
        <h1 className="play-title" title={scenario.title}>{scenario.title}</h1>
        {turn && (
          <div className="gauges">
            <StageDots current={turn.stage} total={turn.total_stages} status={turn.status} />
            <RiskGauge risk={turn.risk} max={turn.max_risk} />
          </div>
        )}
        <button className="ghost play-details-toggle" type="button" popovertarget="play-details"
          aria-label="플레이 정보" title="플레이 정보"><span aria-hidden="true">⋯</span></button>
      </header>

      <aside id="play-details" className="play-details" popover="auto" aria-label="플레이 정보">
        <div className="play-details-heading">
          <span className="ambience-status"><span className="ambience-dot" aria-hidden="true" />{ambience.label}</span>
          <span className="runtime-mode">{runtimeLabel}</span>
        </div>
        <p>{scenario.briefing?.mission || "동료와 안전하게 대피하기"}</p>
        {turn && <p className="muted">{ended ? "플레이 종료" : `이 장면의 위험 행동 ${turn.stage_mistakes ?? 0}회`}</p>}
        {!!turn?.conditions?.length && (
          <div className="condition-trail" aria-label="이전 선택의 영향">
            {turn.conditions.map((label, i) => <span key={i}>{label}</span>)}
          </div>
        )}
        <div className="immersion-controls">
          <button type="button" aria-pressed={immersion.effects} onClick={immersion.toggleEffects}>화면 효과 {immersion.effects ? "켜짐" : "꺼짐"}</button>
          <button type="button" aria-pressed={immersion.sound} onClick={immersion.toggleSound}>환경음 {immersion.sound ? "켜짐" : "꺼짐"}</button>
        </div>
        {immersion.audioError && <p className="ambience-error" role="status">{immersion.audioError}</p>}
      </aside>
      <section className="play-workspace" aria-label="대화 플레이">
        <div className="chat" ref={chatBox} tabIndex={0} role="region" aria-label="상황과 대화">
          <div className="chat-thread" role="log">
            {thread}
            {pending && !showingCut && <Bubble m={{ role: "user", name: "나", text: pending }} dim />}
            {pending && <div className="typing">{showingCut ? "행동이 상황에 반영되고 있어요…" : "상대가 반응하는 중…"}</div>}
            {error && (
              <div className="error-box">
                {error} {!turn && (resumeId
                  ? <button onClick={() => { started.current = true; start(true); }}>새로 시작</button>
                  : <button onClick={() => start()}>다시 시도</button>)}
              </div>
            )}
            {!turn && !error && <div className="loading-note" role="status">{resumeId ? "이전 대화를 불러오는 중…" : "현장 상황을 준비하는 중…"}</div>}
          </div>
        </div>

        {ended ? (
          <div className={`end-banner ${turn.status}`}>
            <span>{turn.status === "cleared" ? "건물 밖 도착 · 판단을 복기하세요" : "대피 중단 · 판단을 복기하세요"}</span>
            <button className="primary" onClick={() => onFinish(turn.session_id)}>리포트 보기</button>
          </div>
        ) : (
          <form className="composer" onSubmit={send}>
            <input
              ref={inputBox}
              value={input}
              aria-label="내가 할 행동"
              onChange={(e) => setInput(e.target.value.slice(0, MAX_LEN))}
              onKeyDown={(e) => { if (e.key === 'Enter' && e.nativeEvent.isComposing) e.preventDefault(); }}
              placeholder={turn ? (scenario.assessment_mode ? "지금 할 행동을 말해 주세요" : "행동을 말하거나, 궁금한 걸 물어보세요") : "준비 중…"}
              disabled={!turn || !!pending}
              autoFocus
            />
            <span className="count">{input.length}/{MAX_LEN}</span>
            <button className="primary" disabled={!turn || !!pending || !input.trim()}>보내기</button>
          </form>
        )}
      </section>
    </main>
  );
}

function SceneFrame({ frame, category, current }) {
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(false);
  const [portraitFailed, setPortraitFailed] = useState(false);
  const hasImage = frame.image && !failed;
  const hasPortrait = frame.portrait && (!frame.integrated || !hasImage) && !portraitFailed;

  return (
    <div className={`scene-frame${loaded || !hasImage ? " is-visible" : ""}`}
      data-scene-kind={current ? frame.kind : undefined}>
      {hasImage
        ? <img className="scene-background" src={sceneAsset(frame.image)} alt={frame.description} loading={current ? "eager" : "lazy"} onLoad={() => setLoaded(true)} onError={() => setFailed(true)} />
        : <div className="scene-placeholder"><span aria-hidden="true">{category}</span></div>}
      {hasPortrait && <img className="scene-portrait" src={sceneAsset(frame.portrait)} alt="" onError={() => setPortraitFailed(true)} />}
      {frame.caption && <span className="scene-caption">{frame.caption}</span>}
    </div>
  );
}

function Bubble({ m, dim, portrait }) {
  if (m.role === "narrator") return <div className="narration">{m.text}</div>;
  if (m.role === "system") return <div className="system-note">{m.text}</div>;
  const mine = m.role === "user";
  return (
    <div className={`bubble-row ${mine ? "mine" : ""} ${dim ? "dim" : ""}`}>
      {!mine && <div className="avatar" aria-hidden="true">
        <span>{m.name.slice(0, 1)}</span>
        {portrait && <img src={sceneAsset(portrait)} alt="" onError={e => { e.currentTarget.hidden = true; }} />}
      </div>}
      <div>
        {!mine && <div className="speaker">{m.name}</div>}
        <div className="bubble">{m.text}</div>
      </div>
    </div>
  );
}

function StageDots({ current, total, status }) {
  return (
    <div className="stage-dots" title={`${current}/${total}단계`}>
      {Array.from({ length: total }, (_, i) => {
        const n = i + 1;
        const done = n < current || status === "cleared";
        return <span key={n} className={done ? "done" : n === current ? "now" : ""} />;
      })}
      <small>{current}/{total}</small>
    </div>
  );
}

function RiskGauge({ risk, max }) {
  const pct = Math.min(100, Math.round((risk / max) * 100));
  return (
    <div className="risk" title="위험도가 끝까지 차면 대피 실패">
      <small>위험도</small>
      <div className="risk-bar">
        <div className={`risk-fill risk-${riskLevel(risk, max)}`} style={{ width: `${pct}%` }} />
      </div>
      <small>{Math.min(risk, max)}/{max}</small>
    </div>
  );
}
