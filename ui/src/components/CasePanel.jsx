import { useState } from "react";
import { api } from "../lib/api.js";
import { useI18n } from "../lib/i18n.jsx";
import { ACTORS, isActionable } from "../lib/queue.js";

const PRIMARY = "min-h-[52px] rounded bg-ink px-4 text-xl font-semibold text-paper hover:bg-tide";
const OUTLINE = "min-h-12 rounded border-2 border-ink bg-sheet px-4 text-lg font-semibold text-ink hover:bg-frost";
const DANGER = "min-h-12 rounded border-2 border-signal bg-sheet px-4 text-lg font-semibold text-signal hover:bg-[#FBEAE8]";

export function CaseActions({ item, kase, role, onChanged, compact = false }) {
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [closing, setClosing] = useState(false);
  const [reason, setReason] = useState("");
  const who = ACTORS[role] || ACTORS.analyst;

  const run = async (fn) => {
    setBusy(true); setError(null);
    try { await fn(); setClosing(false); setReason(""); await onChanged?.(); }
    catch (e) { setError(e.message || t("unknownError")); }
    finally { setBusy(false); }
  };
  const act = (action, extra = {}) => run(() => api.transition(kase.case_id, { action, actor: who.actor, actor_role: who.actor_role, ...extra }));

  if (!kase) {
    if (role !== "coordinator" || !isActionable(item)) return null;
    return (
      <div className="flex flex-col gap-2">
        <button type="button" disabled={busy} className={PRIMARY}
          onClick={() => run(() => api.createCase({ dma_id: item.dma_id, owner: who.actor, actor: who.actor, actor_role: who.actor_role }))}>
          {busy ? t("working") : t("openCase")}
        </button>
        {error && <p role="alert" className="m-0 text-base text-signal">{error}</p>}
      </div>
    );
  }
  const actions = (kase.allowed_actions || []).filter((a) => who.actions.includes(a));
  if (!actions.length) return null;
  const suggested = item?.crew_suggestion?.crew_id;
  const label = (a) => (a === "assign" ? (suggested ? t("a_assign", { crew: suggested }) : t("a_assign_plain")) : t(`a_${a}`));
  const order = ["assign", "acknowledge", "start", "resolve", "reopen", "escalate", "close_false_positive"];
  const sorted = order.filter((a) => actions.includes(a));
  const [first, ...others] = sorted.filter((a) => a !== "escalate" && a !== "close_false_positive");
  const secondary = [...others, ...sorted.filter((a) => a === "escalate" || a === "close_false_positive")];
  return (
    <div className="flex flex-col gap-2.5">
      {first && (
        <button type="button" disabled={busy} className={PRIMARY} onClick={() => act(first)}>{busy ? t("working") : label(first)}</button>
      )}
      {secondary.length > 0 && !closing && (
        <div className={`grid gap-2.5 ${compact || secondary.length === 1 ? "grid-cols-1" : "grid-cols-2"}`}>
          {secondary.map((a) => (
            <button key={a} type="button" disabled={busy} className={a === "escalate" ? DANGER : OUTLINE}
              onClick={() => (a === "close_false_positive" ? setClosing(true) : act(a))}>{label(a)}</button>
          ))}
        </div>
      )}
      {closing && (
        <form className="flex flex-col gap-2 border-2 border-ink bg-sheet p-3"
          onSubmit={(e) => { e.preventDefault(); if (reason.trim()) act("close_false_positive", { reason: reason.trim() }); }}>
          <label htmlFor="fp-reason" className="text-lg font-semibold">{t("reasonPrompt")}</label>
          <input id="fp-reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("reasonPlaceholder")} required
            className="min-h-12 rounded border-2 border-quiet px-3 text-lg" autoFocus />
          <div className="grid grid-cols-2 gap-2">
            <button type="submit" disabled={busy || !reason.trim()} className={OUTLINE}>{t("confirmClose")}</button>
            <button type="button" className={OUTLINE} onClick={() => setClosing(false)}>{t("cancel")}</button>
          </div>
        </form>
      )}
      {error && <p role="alert" className="m-0 text-base text-signal">{error}</p>}
    </div>
  );
}

export default function CasePanel({ item, kase, role, onChanged }) {
  const { t, digits, hm } = useI18n();
  const audit = kase?.audit || [];
  const actorName = (a) => ({ coordinator_night: t("coordinator"), crew_lead_night: t("crewLead"), analyst: t("analyst") }[a] || a.replace(/^system:/, ""));
  return (
    <div>
      <h2 className="m-0 mb-3 text-2xl font-bold">
        {kase ? t("caseTitle", { id: digits(kase.case_id.replace("CASE-", "")) }) : t("noCase")}
        {kase && <span className="ml-2 text-lg font-normal text-quiet">{t(`s_${kase.status}`)}</span>}
      </h2>
      {!kase && <p className="m-0 mb-3 text-lg text-quiet">{t("noCaseYet")}</p>}
      {audit.length > 0 && (
        <ol className="m-0 list-none p-0 text-lg">
          {audit.map((a, i) => (
            <li key={a.id} className="grid grid-cols-[20px_1fr] gap-3 pb-3">
              <svg width="20" height="20" aria-hidden="true" className="mt-1">
                <circle cx="10" cy="10" r="7" fill={i === audit.length - 1 ? "#0E3A5B" : "#F3F7F9"} stroke="#0E3A5B" strokeWidth="2.5" />
              </svg>
              <span>
                <b>{t(`ev_${a.action}`)}</b>, {actorName(a.actor)} <span className="num text-quiet">{hm(a.data_as_of)}</span>
                {a.note && <span className="block text-base text-quiet">{a.note}</span>}
              </span>
            </li>
          ))}
        </ol>
      )}
      {kase?.wo_closed && kase.status !== "RESOLVED" && (
        <p className="mt-0 mb-3 border-l-4 border-ochre bg-ochre-wash px-3 py-2 text-lg">{t("woClosedReady")}</p>
      )}
      <CaseActions item={item} kase={kase} role={role} onChanged={onChanged} />
    </div>
  );
}
