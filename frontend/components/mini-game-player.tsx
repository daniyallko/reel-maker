"use client";

import { useState } from "react";
import { ArrowClockwise, Check, MapPin, Trophy } from "@phosphor-icons/react";
import { GAME_FORMATS, type Game } from "@/lib/mini-game";

function feedbackSound(correct: boolean) {
  if (typeof AudioContext === "undefined") return;
  const ctx = new AudioContext();
  const note = ctx.createOscillator();
  const gain = ctx.createGain();
  note.frequency.setValueAtTime(correct ? 660 : 235, ctx.currentTime);
  note.frequency.exponentialRampToValueAtTime(correct ? 900 : 180, ctx.currentTime + .11);
  gain.gain.setValueAtTime(.08, ctx.currentTime);
  gain.gain.exponentialRampToValueAtTime(.001, ctx.currentTime + .16);
  note.connect(gain).connect(ctx.destination);
  note.start();
  note.stop(ctx.currentTime + .16);
  note.onended = () => { void ctx.close(); };
}

export function MiniGamePlayer({ game }: { game: Game }) {
  const [done, setDone] = useState<number[]>([]);
  const [feedback, setFeedback] = useState("");
  const [success, setSuccess] = useState(true);
  const deck = game.items.map((_, i) => i).sort((a, b) => ((a + 2) * 7 % 13) - ((b + 2) * 7 % 13));
  const current = deck.find((index) => !done.includes(index));
  const complete = done.length === game.items.length;
  const remaining = deck.filter((i) => !done.includes(i));

  function choose(index: number, correct: boolean, message: string) {
    setSuccess(correct);
    setFeedback(message);
    if (correct) setDone((previous) => previous.includes(index) ? previous : [...previous, index]);
    if (game.sound) feedbackSound(correct);
  }

  return <section className={`mg-player theme-${game.theme} font-${game.font}`} aria-label="Game player">
    <div className="mg-player-head">
      <div><p className="mg-player-format">{GAME_FORMATS[game.kind].name}</p><h2>{game.title}</h2></div>
      <div className="mg-score"><Trophy size={17} weight="fill" /> <span>{done.length * game.points} pts</span></div>
    </div>
    <p className="mg-instructions">{game.instructions}</p>
    <div className="mg-progress" aria-label={`${done.length} of ${game.items.length} completed`}>
      {game.items.map((_, index) => <span key={index} data-filled={index < done.length} />)}
    </div>
    <div className="mg-board">
      {complete ? <div className="mg-finish">
        <span className="mg-finish-icon"><Trophy size={31} weight="fill" /></span>
        <h3>Game complete!</h3><p>{done.length * game.points} points earned</p>
        <button type="button" className="mg-replay" onClick={() => { setDone([]); setFeedback(""); }}><ArrowClockwise size={17} /> Play again</button>
      </div> : game.kind === "order" ? <>
        <div className="mg-order-track" aria-label="Your sequence">
          {game.items.map((_, i) => <div key={i} className={i < done.length ? "mg-slot filled" : "mg-slot"}>
            {i < done.length ? <Check size={15} weight="bold" /> : <span>{i + 1}</span>}
            <b>{i < done.length ? game.items[done[i]].label : i === done.length ? "Next step?" : ""}</b>
          </div>)}
        </div>
        <div className="mg-answer-grid">
          {remaining.map((index) => <button type="button" key={index} onClick={() => choose(index, index === done.length,
            index === done.length ? game.items[index].detail : "Try a different step.")}>{game.items[index].label}</button>)}
        </div>
      </> : game.kind === "sort" && current !== undefined ? <>
        <div className="mg-sort-card"><span>Which group?</span><b>{game.items[current].label}</b></div>
        <div className="mg-answer-grid">
          {game.groups.map((group, index) => <button type="button" key={index} onClick={() => choose(current,
            index === game.items[current].group, index === game.items[current].group ? game.items[current].detail : "Try the other group.")}>{group}</button>)}
        </div>
      </> : <div className="mg-hotspots">
        {deck.map((index) => <button type="button" key={index} className="mg-hotspot" aria-pressed={done.includes(index)}
          onClick={() => choose(index, true, game.items[index].detail)}>
          {done.includes(index) ? <Check size={22} /> : <MapPin size={22} weight="fill" />}<span>{game.items[index].label}</span>
        </button>)}
      </div>}
    </div>
    <p className="mg-game-feedback" role="status" data-correct={success}>{feedback || (game.kind === "order" ? "Pick the first step to start." : "Choose a card to start.")}</p>
  </section>;
}
