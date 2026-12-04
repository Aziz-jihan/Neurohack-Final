// Small helpers that read meaning out of queue items, shared by every view.
export const isActionable = (it) => it && it.next_step && it.next_step !== "monitor";
export const confWord = (c) => (c >= 0.8 ? "confHigh" : c >= 0.5 ? "confMedium" : "confLow");
export const FACTORS = ["loss_risk", "impact", "report_signal", "sla_urgency"];
export const ROLES = ["temporal", "hydraulic", "reports", "impact"];

export function feedSummary(queue, status) {
  const degraded = queue?.degraded_dmas?.length || 0;
  return { degraded, fallback: queue?.ranker_mode === "fallback", statusDegraded: status?.status === "degraded" };
}

export function keyCounts(items) {
  const act = items.filter(isActionable).length;
  return {
    act,
    quiet: items.length - act,
    live: items.filter((i) => !i.degraded && !i.review_required).length,
    review: items.filter((i) => i.review_required).length,
    frozen: items.filter((i) => i.degraded || i.rank_frozen).length,
  };
}

export function crewLoad(crew, items) {
  const assigned = items.filter((i) => i.case_assigned_to === crew.crew_id).length;
  const suggested = items.filter((i) => i.crew_suggestion?.crew_id === crew.crew_id && i.crew_suggestion.status === "suggested").length;
  return { assigned, suggested, total: assigned + suggested };
}

export const ACTORS = {
  coordinator: { actor: "coordinator_night", actor_role: "coordinator",
    actions: ["assign", "escalate", "resolve", "close_false_positive", "reopen"] },
  crew: { actor: "crew_lead_night", actor_role: "crew_lead", actions: ["acknowledge", "start", "resolve", "escalate"] },
  analyst: { actor: "analyst", actor_role: "analyst", actions: [] },
};
