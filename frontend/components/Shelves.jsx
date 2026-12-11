"use client";
// HIM Library pages: group-shared PDFs, sermons, and study notes with reading progress.
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api } from "../lib/api";
import { idbGet, idbPut } from "../lib/db";
import { loadPdfjs } from "../lib/pdfText";

const COLORS = ["#7B5BB5", "#3D8FD9", "#B7791F", "#D9603B", "#D6587E"]; // section dots and bars, in programme order
const KIND = {
  pdf: { title: "Books", intro: "Books and PDFs shared with your groups, ready to read.", noun: "books", done: "read",
         labels: ["Read", "Continue", "Start now"], stats: ["Read", "In progress", "Not started"] },
  sermon: { title: "Sermons", intro: "Grouped by discipleship stage. Your place is saved every few seconds.", noun: "sermons", done: "finished",
            labels: ["Again", "Resume", "Listen"], stats: ["Finished", "In progress", "Not started"] },
  notes: { title: "Study notes", intro: "Notes and outlines shared with your groups.", noun: "notes", done: "read",
           labels: ["Read", "Continue", "Open"], stats: ["Read", "In progress", "Not started"] },
};
export const SHELF_KIND = { pdfs: "pdf", sermons: "sermon", studynotes: "notes" }; // tab -> kind
const PAGE_MINUTES = 1.3; // reading time estimate per page
const pct = (f) => Math.round(f * 100);
const hm = (s) => { const m = s > 0 ? Math.max(1, Math.round(s / 60)) : 0; return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m} min`; };
const local = (k) => { try { return localStorage.getItem(k); } catch { return null; } };

function docItem(d) {
  const pages = d.pages || Number(local("pages:" + d.id)) || 0;
  const status = pages && d.last_page >= pages ? "done" : d.last_page > 1 || d.last_paragraph > 0 ? "going" : "new";
  const frac = status === "done" ? 1 : status === "going" && pages ? d.last_page / pages : 0;
  const size = pages
    ? d.format === "epub" ? `${pages} chapters` : `${pages} pages · ${Math.max(1, Math.round(pages * PAGE_MINUTES))} min`
    : d.format === "epub" ? "Counting chapters…" : "Counting pages…";
  return { id: d.id, title: d.title.replace(/\.(pdf|epub)$/i, ""), section: d.section, author: d.author, pages, format: d.format, status, frac,
           href: `/reader/?id=${d.id}`, last: d.last_page, kind: d.kind,
           shared_groups: d.shared_groups || [], doc: true, position: 0, duration: 0,
           meta: status === "going" ? `${size} · ${pct(frac)}% read` : size };
}

function sermonItem(s) {
  const status = s.duration && s.position >= s.duration - 20 ? "done" : s.position > 5 ? "going" : "new";
  const frac = status === "done" ? 1 : s.duration ? s.position / s.duration : 0;
  return { id: s.id, title: s.title, section: s.section, groups: [], status, frac, position: s.position, duration: s.duration,
           href: `/sermon/?id=${s.id}&t=${status === "going" ? Math.floor(s.position) : 0}`,
           meta: `${s.speaker ? s.speaker + " · " : ""}${hm(s.duration)}`,
           state: status === "done" ? "Finished" : status === "going" ? `${pct(frac)}% · ${hm(s.duration - s.position)} left` : "Not started" };
}

const Svg = ({ d, size = 16, fill }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill={fill ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>
);
const PLAY = <path d="M7 4l13 8-13 8z" />;
const CHECK = <path d="M5 12l5 5 9-10" />;
const AGAIN = <path d="M4 12a8 8 0 108-8 8 8 0 00-6 2.7M4 4v4h4" />;
const NEXT = <path d="M9 6l6 6-6 6" />;
const DOC = <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v4h4M9 12h6M9 16h6" /></>;

function PdfThumbnail({ id, title }) {
  const ref = useRef(null);
  const [src, setSrc] = useState("");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    let objectUrl = "";
    const show = (blob) => {
      if (!active || !blob) return;
      objectUrl = URL.createObjectURL(blob);
      setSrc(objectUrl);
    };
    const render = async () => {
      try {
        let cover = await idbGet("covers", id);
        if (!cover) {
          let blob = await idbGet("pdfs", id);
          if (!blob) {
            const response = await api(`/api/documents/${id}/file`, { raw: true });
            blob = await response.blob();
          }
          const pdfjs = await loadPdfjs();
          const pdf = await pdfjs.getDocument({ data: new Uint8Array(await blob.arrayBuffer()) }).promise;
          try {
            const page = await pdf.getPage(1);
            const base = page.getViewport({ scale: 1 });
            const viewport = page.getViewport({ scale: 220 / base.width });
            const canvas = document.createElement("canvas");
            canvas.width = Math.ceil(viewport.width);
            canvas.height = Math.ceil(viewport.height);
            const context = canvas.getContext("2d", { alpha: false });
            if (!context) throw new Error("Could not create a PDF thumbnail.");
            await page.render({ canvasContext: context, viewport }).promise;
            cover = await new Promise((resolve, reject) => {
              canvas.toBlob((result) => result ? resolve(result) : reject(new Error("Could not save the PDF thumbnail.")), "image/jpeg", 0.85);
            });
            await idbPut("covers", id, cover);
          } finally {
            await pdf.destroy();
          }
        }
        show(cover);
      } catch (error) {
        if (active) {
          console.error(`Could not load a thumbnail for "${title}".`, error);
          setFailed(true);
        }
      }
    };
    const node = ref.current;
    let observer;
    if (node && typeof IntersectionObserver !== "undefined") {
      observer = new IntersectionObserver((entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          observer.disconnect();
          render();
        }
      }, { rootMargin: "160px" });
      observer.observe(node);
    } else {
      render();
    }
    return () => {
      active = false;
      observer?.disconnect();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [id, title]);

  return (
    <span ref={ref} className="sh-doc-thumb" aria-hidden="true">
      {src ? <img src={src} alt="" /> : failed ? <span>Preview unavailable</span> : <Svg size={20} d={DOC} />}
    </span>
  );
}

function Action({ item, kind }) {
  const [doneLabel, goLabel, newLabel] = KIND[kind].labels;
  const cls = item.status === "done" ? "ghost" : item.status === "going" ? "go" : "new";
  const icon = item.status === "done" ? (kind === "pdf" ? CHECK : AGAIN) : item.status === "new" ? PLAY : null;
  const label = item.status === "done" ? doneLabel : item.status === "going" ? goLabel : newLabel;
  return <Link className={"sh-btn " + cls} href={item.href}>{icon && <Svg size={13} fill={icon === PLAY} d={icon} />}{label}</Link>;
}

const Bar = ({ item, color }) => (
  <div className="sh-bar"><i style={{ width: `${pct(item.frac)}%`, background: item.status === "done" ? "var(--good)" : color }} /></div>
);

const Tags = ({ item }) => {
  return (
    (item.shared_groups.length > 0 || item.shared) && (
      <span className="sh-tags">
        {item.shared_groups.map((group) => <i className="group" key={`group-${group}`}>Group · {group}</i>)}
        {!item.shared_groups.length && item.shared && <i>Shared with you</i>}
      </span>
    )
  );
};

function Row({ item, kind, color }) {
  return (
    <article className="sh-book-card" style={{ "--c": color }}>
      <Link href={item.href} className="sh-book-cover" aria-label={`Open ${item.title}`}>
        <PdfThumbnail id={item.id} title={item.title} />
        <span className="sh-book-cover-type">{item.kind === "book" ? "BOOK" : item.kind === "notes" ? "NOTES" : "PDF"}</span>
      </Link>
      <div className="sh-book-meta">
        <Link href={item.href} className="sh-book-title">{item.title}</Link>
        <small>{item.author ? `${item.author} · ` : ""}{item.meta}</small>
        <Tags item={item} />
        <Bar item={item} color={color} />
        <Action item={item} kind={kind} />
      </div>
    </article>
  );
}

function SermonCard({ item, color, onPlay }) {
  const [doneLabel, goLabel, newLabel] = KIND.sermon.labels;
  const cls = item.status === "done" ? "ghost" : item.status === "going" ? "go" : "new";
  const label = item.status === "done" ? doneLabel : item.status === "going" ? goLabel : newLabel;
  return (
    <div className="sh-row sermon" style={{ "--c": color }}>
      <button type="button" className="sh-thumb" aria-label={`Play ${item.title}`} onClick={() => onPlay(item)}>
        <span className="sh-thumb-play"><Svg size={12} fill d={PLAY} /></span>
        <span className="sh-wave" aria-hidden="true">{[5, 9, 6, 11, 7, 10, 5, 8].map((h, i) => <i key={i} style={{ height: h }} />)}</span>
      </button>
      <div className="sh-row-main">
        <button type="button" className="sh-row-title" onClick={() => onPlay(item)}>{item.title}</button>
        <small>{item.meta}</small>
        <Bar item={item} color={color} />
        <small>{item.state}</small>
      </div>
      <button type="button" className={"sh-btn " + cls} onClick={() => onPlay(item)}>
        <Svg size={13} fill d={PLAY} />{label}
      </button>
    </div>
  );
}

function MiniPlayer({ item, onPosition, autoPlayToken = 0 }) {
  const audio = useRef(null);
  const saved = useRef(item.position);
  const handledAutoPlay = useRef(0);
  const mounted = useRef(true);
  const loading = useRef(false);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [now, setNow] = useState(item.position);
  const [rate, setRate] = useState(1);
  const [error, setError] = useState("");
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; if (url) URL.revokeObjectURL(url); };
  }, [url]);

  function save(t) {
    saved.current = t;
    onPosition(item.id, t);
    api(`/api/sermons/${item.id}/position`, { method: "PUT", body: { position: t } }).catch(() => {});
  }
  const loadAudio = useCallback(async () => {
    if (loading.current) return;
    loading.current = true;
    setBusy(true);
    setError("");
    try {
      const blob = await (await api(`/api/transcriptions/${item.id}/listen/audio`, { raw: true })).blob();
      const objectUrl = URL.createObjectURL(blob);
      if (!mounted.current) {
        URL.revokeObjectURL(objectUrl);
        return;
      }
      setUrl(objectUrl);
      try { localStorage.setItem("last-sermon", item.id); } catch {}
    } catch (err) {
      if (mounted.current) setError(err.message || "Could not load this sermon recording.");
    } finally {
      loading.current = false;
      if (mounted.current) setBusy(false);
    }
  }, [item.id]);
  async function toggle() {
    const a = audio.current;
    if (url) {
      if (a.paused) {
        try { await a.play(); } catch { setError("Playback could not start. Tap play to try again."); }
      } else {
        a.pause();
      }
      return;
    }
    await loadAudio();
  }
  useEffect(() => {
    if (!autoPlayToken || handledAutoPlay.current === autoPlayToken) return;
    handledAutoPlay.current = autoPlayToken;
    if (url) {
      audio.current?.play().catch(() => setError("Playback could not start. Tap play to try again."));
    } else {
      loadAudio();
    }
  }, [autoPlayToken, loadAudio, url]);
  const skip = (s) => { if (audio.current && url) audio.current.currentTime = Math.max(0, audio.current.currentTime + s); };
  const speed = () => { const r = rate >= 2 ? 1 : rate + 0.25; setRate(r); if (audio.current) audio.current.playbackRate = r; };

  return (
    <div className="sh-player" aria-label="Sermon player">
      <span className="sh-thumb small"><span className="sh-thumb-play"><Svg size={11} fill d={PLAY} /></span></span>
      <div className="sh-player-main">
        <b>{item.title}</b>
        <small>{item.meta.split(" · ")[0]} · {hm(now)} / {hm(item.duration)}</small>
        <div className="sh-bar"><i style={{ width: `${item.duration ? (now / item.duration) * 100 : 0}%` }} /></div>
      </div>
      <button className="sh-round" onClick={() => skip(-15)} aria-label="Back 15 seconds"><Svg size={17} d={AGAIN} /></button>
      <button className="sh-round big" onClick={toggle} disabled={busy} aria-label={playing ? "Pause" : "Play"}>
        {busy ? "…" : <Svg size={18} fill d={playing ? <path d="M7 5h3v14H7zM14 5h3v14h-3z" /> : PLAY} />}
      </button>
      <button className="sh-round flip" onClick={() => skip(15)} aria-label="Forward 15 seconds"><Svg size={17} d={AGAIN} /></button>
      <button className="sh-speed" onClick={speed} aria-label="Playback speed">{rate.toFixed(rate % 1 ? 2 : 1)}x</button>
      <audio ref={audio} src={url || undefined}
        onLoadedMetadata={(e) => { e.currentTarget.currentTime = item.status === "done" ? 0 : now; e.currentTarget.playbackRate = rate; e.currentTarget.play().catch(() => setError("Playback could not start. Tap play to try again.")); }}
        onError={() => setError("Could not play this sermon recording. Please try again.")}
        onPlay={() => setPlaying(true)}
        onPause={(e) => { setPlaying(false); save(e.currentTarget.currentTime); }}
        onTimeUpdate={(e) => { const t = e.currentTarget.currentTime; setNow(t); if (Math.abs(t - saved.current) >= 5) save(t); }} />
      {error && <span className="sh-player-error" role="alert">{error}</span>}
    </div>
  );
}

export default function Shelves({ kind, docs, sermons, sections, memberGroups = [], streak, setTab, onSermonPosition }) {
  const [focus, setFocus] = useState("");
  const [group, setGroup] = useState("");
  const [selectedSermonId, setSelectedSermonId] = useState("");
  const [autoPlayId, setAutoPlayId] = useState("");
  const [autoPlayRequest, setAutoPlayRequest] = useState(0);
  useEffect(() => {
    setFocus("");
    setGroup("");
    setSelectedSermonId("");
    setAutoPlayId("");
    setAutoPlayRequest(0);
  }, [kind]);
  const K = KIND[kind];
  const written = docs.filter((d) => (d.shared || d.shared_groups?.length)
    && (kind === "pdf" ? d.kind === "pdf" || d.kind === "book" : d.kind === kind)).map(docItem);
  const all = kind === "sermon" ? sermons.map(sermonItem) : written;
  const availableGroups = [...new Set([...memberGroups, ...written.flatMap((item) => item.shared_groups)])].sort((a, b) => a.localeCompare(b));
  const items = group && kind !== "sermon" ? all.filter((i) => i.shared_groups.includes(group)) : all;
  const colorOf = (name) => { const i = sections.findIndex((s) => s.name === name); return i < 0 ? "var(--muted)" : COLORS[i % COLORS.length]; };
  const known = new Set(sections.map((s) => s.name));
  const stageGroups = [...sections, { name: "Not sorted yet", short: "Not sorted" }]
    .map((s) => ({ ...s, color: colorOf(s.name),
                   items: items.filter((i) => (s.short === "Not sorted" ? !known.has(i.section) : i.section === s.name)) }))
    .filter((g) => g.items.length);
  const groups = kind === "sermon" ? stageGroups : [];
  const empty = sections.filter((s) => !groups.some((g) => g.name === s.name)).length;
  const count = (st) => items.filter((i) => i.status === st).length;
  const done = count("done");
  const total = kind === "sermon" ? items.reduce((t, i) => t + i.duration, 0) : items.length;
  const progress = kind === "sermon" ? items.reduce((t, i) => t + Math.min(i.position, i.duration), 0) : done;
  const going = items.filter((i) => i.status === "going");
  const lastId = local(kind === "sermon" ? "last-sermon" : "last");
  const playable = items;
  const resume = playable.find((i) => i.status === "going" && i.id === lastId) || playable.find((i) => i.status === "going") || playable.find((i) => i.status === "new");
  const selectedSermon = playable.find((item) => item.id === selectedSermonId) || resume;
  const playSermon = (item) => {
    setSelectedSermonId(item.id);
    setAutoPlayId(item.id);
    setAutoPlayRequest((request) => request + 1);
  };
  const shown = focus ? groups.filter((g) => g.name === focus) : groups;
  const busyFirst = [...shown].sort((a, b) => (b.items.some((i) => i.status === "going") - a.items.some((i) => i.status === "going")));
  const open = kind === "sermon" && !focus ? busyFirst.slice(0, 2) : shown;
  const rows = kind === "sermon" && !focus ? shown.filter((g) => !open.includes(g)) : [];

  const head = (g, all) => {
    const gDone = g.items.filter((i) => i.status === "done").length;
    return (
      <div className="sh-head" style={{ "--c": g.color }}>
        <h2><i className="sh-dot" />{g.name}<small>{gDone} of {g.items.length} {K.done}</small></h2>
        <span className="sh-mini"><i style={{ width: `${pct(gDone / g.items.length)}%` }} /></span>
        {all ? <button className="sh-all" onClick={() => setFocus("")}>All sections</button>
             : <button className="sh-all" onClick={() => { setFocus(g.name); window.scrollTo({ top: 0, behavior: "smooth" }); }}>See all <Svg size={13} d={NEXT} /></button>}
      </div>
    );
  };
  const body = (g) => {
    const list = focus ? g.items : g.items.slice(0, 6);
    return <div className="sh-grid">{list.map((it) => <SermonCard key={it.id} item={it} color={g.color} onPlay={playSermon} />)}</div>;
  };

  return (
    <div className={"shelves" + (kind === "sermon" && resume ? " with-player" : "")}>
      <div className="sh-top">
        <div>
          <div className="greet">HIM Library</div>
          <h1 className="title">{K.title}</h1>
          <p className="muted sh-intro">{K.intro}</p>
        </div>
        <div className="sh-top-right">
          <div className="sh-seg" role="group" aria-label="Library">
            {[["pdfs", "Books"], ["sermons", "Sermons"], ["studynotes", "Notes"]].map(([t, label]) => (
              <button key={t} className={SHELF_KIND[t] === kind ? "on" : ""} aria-pressed={SHELF_KIND[t] === kind} onClick={() => setTab(t)}>{label}</button>
            ))}
          </div>
          <span className="sh-streak"><Svg size={13} d={<path d="M12 2l2.4 6.6L21 11l-6.6 2.4L12 20l-2.4-6.6L3 11l6.6-2.4z" />} /><b>{streak}</b> day streak</span>
        </div>
      </div>

      <section className="sh-card">
        <div className="sh-progress">
          <span className="eyebrow">YOUR PROGRESS IN {K.title.toUpperCase()}</span>
          <div className="sh-big"><b>{total ? pct(progress / total) : 0}%</b>
            <span>{kind === "sermon" ? `${hm(progress)} of ${hm(total)} listened` : `${done} of ${items.length} ${K.noun} ${K.done}`}</span></div>
          <div className="sh-bar thick"><i style={{ width: `${total ? pct(progress / total) : 0}%` }} /></div>
        </div>
        <div className="sh-side">
          <div className="sh-stats">
            {[done, going.length, count("new")].map((n, i) => <div key={i}><b>{n}</b><small>{K.stats[i]}</small></div>)}
          </div>
          {resume && (
            kind === "sermon" ? <button type="button" className="sh-resume" onClick={() => playSermon(resume)}>
              <Svg size={15} fill d={PLAY} />
              <span><b>Resume: {resume.title}</b>
                <small>{kind === "sermon" ? (resume.status === "going" ? `${hm(resume.duration - resume.position)} left` : "Start listening")
                  : resume.pages ? `${resume.format === "epub" ? "Chapter" : "Page"} ${resume.last} of ${resume.pages}` : "Start reading"}</small></span>
            </button> : <Link className="sh-resume" href={resume.href}>
              <Svg size={15} fill d={PLAY} />
              <span><b>Resume: {resume.title}</b>
                <small>{resume.pages ? `${resume.format === "epub" ? "Chapter" : "Page"} ${resume.last} of ${resume.pages}` : "Start reading"}</small></span>
            </Link>
          )}
        </div>
      </section>

      {kind !== "sermon" && availableGroups.length > 0 && (
        <div className="sh-chips" role="group" aria-label="Filter by your groups">
          <span className="sh-chips-label">Your groups</span>
          <button className={"chip" + (!group ? " on" : "")} aria-pressed={!group} onClick={() => setGroup("")}>Everyone</button>
          {availableGroups.map((name) => (
            <button key={name} className={"chip" + (group === name ? " on" : "")} aria-pressed={group === name} onClick={() => setGroup(name)}>{name}</button>
          ))}
        </div>
      )}
      {kind === "sermon" && groups.length > 0 && (
        <div className="sh-chips" role="group" aria-label="Discipleship stages">
          <span className="sh-chips-label">Discipleship stage</span>
          <button className={"chip" + (!focus ? " on" : "")} onClick={() => setFocus("")}>All {groups.length}</button>
          {groups.map((g) => <button key={g.name} className={"chip" + (focus === g.name ? " on" : "")} onClick={() => setFocus(g.name)}>{g.short}</button>)}
        </div>
      )}

      {items.length === 0 ? (
        <div className="empty-library">
          <b>No {K.noun} yet</b>
          <span className="muted">{kind !== "sermon" && group ? `No ${K.noun} are shared with ${group} yet.`
            : kind === "sermon" ? "Uploaded sermon audio appears here."
            : kind === "notes" ? "Add study notes or outlines with the + button."
            : "Books and PDFs shared with your group will appear here automatically."}</span>
        </div>
      ) : kind !== "sermon" ? (
        <section className="sh-section sh-books-section">
          <div className="sh-books-heading">
            <h2>{group || (kind === "pdf" ? "Shared books" : "Shared notes")}</h2>
            <small>{items.length} {K.noun}</small>
          </div>
          <div className="sh-book-grid">
            {items.map((item) => (
              <Row key={item.id} item={item} kind={kind} color={colorOf(item.section)} />
            ))}
          </div>
        </section>
      ) : (
        open.map((g) => <section key={g.name} className="sh-section">{head(g, !!focus)}{body(g)}</section>)
      )}

      {rows.length > 0 && (
        <section className="sh-section">
          <div className="sh-head plain"><h2>More sections</h2><small className="muted">Tap a section to open its PDFs</small></div>
          <div className="sh-rows">
            {rows.map((g) => {
              const f = g.items.filter((i) => i.status === "done").length / g.items.length;
              return (
                <button key={g.name} className="sh-more" style={{ "--c": g.color }} onClick={() => setFocus(g.name)}>
                  <i className="sh-dot" /><b>{g.name}</b><small>{g.items.length} PDFs</small>
                  <span className="sh-mini wide"><i style={{ width: `${pct(f)}%` }} /></span><b className="sh-pct">{pct(f)}%</b><Svg size={15} d={NEXT} />
                </button>
              );
            })}
          </div>
        </section>
      )}
      {kind === "sermon" && !focus && items.length > 0 && empty > 0 && (
        <p className="sh-note">{empty} {empty === 1 ? "section has" : "sections have"} no {K.noun} yet. They will appear here as soon as {K.noun} are added.</p>
      )}

      {kind === "sermon" && selectedSermon && <MiniPlayer key={selectedSermon.id} item={selectedSermon} onPosition={onSermonPosition}
        autoPlayToken={autoPlayId === selectedSermon.id ? autoPlayRequest : 0} />}
    </div>
  );
}
