import { useState } from "react";
import { sceneAsset } from "../ui.js";

const DEFAULT_COVERS = {
  earthquake_school: "earthquake_school/stage1-ai.jpg",
  elevator_apartment: "elevator_apartment/cover-ai.png",
  fire_office: "fire_office/stage1-ai.jpg",
};

export default function ScenarioCover({ scenario }) {
  const [failed, setFailed] = useState([]);
  const cover = [scenario.thumbnail, DEFAULT_COVERS[scenario.id]]
    .find(path => path && !failed.includes(path));
  return (
    <div className="thumb" data-category={scenario.category}>
      {cover
        ? <img src={sceneAsset(cover)} alt="" onError={() => setFailed(previous => [...previous, cover])} />
        : <span aria-hidden="true">{scenario.category}</span>}
    </div>
  );
}
