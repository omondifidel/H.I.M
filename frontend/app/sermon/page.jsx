"use client";
// Audio-only sermon player: opens at ?t=<seconds> and resumes the listener's place.
import { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { api } from "../../lib/api";
import { clock } from "../../components/DeepSearch";

function Sermon() {
  const sp = useSearchParams();
  const id = sp.get("id");
  const t = Number(sp.get("t")) || 0;
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [audioUrl, setAudioUrl] = useState(null);
  const [audioNote, setAudioNote] = useState("");
  const audioRef = useRef(null);
  const started = useRef(false);
  const saved = useRef(t);
  function savePlace(seconds) {
    saved.current = seconds;
    api(`/api/sermons/${id}/position`, { method: "PUT", body: { position: seconds } }).catch(() => {});
  }
  useEffect(() => { try { localStorage.setItem("last-sermon", id); } catch {} }, [id]);

  useEffect(() => {
    let url = null, gone = false;
    (async () => {
      try {
        const sermons = await api("/api/sermons");
        const s = sermons.find((sermon) => sermon.id === id);
        if (!s) throw new Error("Sermon audio not found.");
        if (gone) return;
        setData(s);
        setAudioNote("Loading the recording…");
        const blob = await (await api(`/api/transcriptions/${id}/listen/audio`, { raw: true })).blob();
        if (gone) return;
        url = URL.createObjectURL(blob);
        setAudioUrl(url);
        setAudioNote("");
      } catch (e) {
        if (!gone) setError(e.status === 401 ? "Please sign in to listen." : e.message || "Could not load this sermon.");
      }
    })();
    return () => { gone = true; if (url) URL.revokeObjectURL(url); };
  }, [id]);

  if (error) return <main className="wrap" style={{ paddingTop: 40 }}><p className="err">{error}</p><Link className="btn ghost" href="/">Back to the library</Link></main>;
  if (!data) return <main className="wrap" style={{ paddingTop: 40 }}><p className="muted">Opening the sermon…</p></main>;

  return (
    <main className="wrap sermon-view">
      <div className="row between" style={{ paddingTop: 20 }}>
        <Link className="chip sm" href="/" style={{ display: "inline-flex", alignItems: "center" }}>← Back</Link>
      </div>
      <div className="greet" style={{ marginTop: 16 }}>Sermon · {clock(data.duration)}</div>
      <h1 className="title">{data.title}</h1>

      <div className="sermon-player">
        {audioUrl ? (
          <audio ref={audioRef} src={audioUrl} controls preload="metadata" style={{ width: "100%" }}
            onLoadedMetadata={(e) => { if (!started.current) { started.current = true; e.currentTarget.currentTime = t; e.currentTarget.play().catch(() => {}); } }}
            onPause={(e) => savePlace(e.currentTarget.currentTime)}
            onTimeUpdate={(e) => { const seconds = e.currentTarget.currentTime; if (Math.abs(seconds - saved.current) >= 5) savePlace(seconds); }} />
        ) : <p className="muted sm">{audioNote}</p>}
      </div>
    </main>
  );
}

export default function SermonPage() {
  return (
    <Suspense fallback={null}>
      <Sermon />
    </Suspense>
  );
}
