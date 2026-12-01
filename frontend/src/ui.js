// 여러 화면에서 같이 쓰는 작은 도우미들

export function sceneAsset(path) {
  return `/scenes/${path.split("/").map(encodeURIComponent).join("/")}`;
}

// 위험도 비율에 따라 색 단계
export function riskLevel(risk, maxRisk) {
  const ratio = maxRisk ? risk / maxRisk : 0;
  if (ratio >= 2 / 3) return "high";
  if (ratio >= 1 / 3) return "mid";
  return "low";
}
