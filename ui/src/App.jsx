import { useEffect, useMemo, useState } from "react";
import { api, usePoll } from "./lib/api.js";
import { I18nContext, makeI18n } from "./lib/i18n.jsx";
import Header from "./components/Header.jsx";
import Banners, { ErrorPanel } from "./components/Banners.jsx";
import QueueView from "./views/QueueView.jsx";
import EvidenceView from "./views/EvidenceView.jsx";
import CrewView from "./views/CrewView.jsx";
import AnalystView from "./views/AnalystView.jsx";

// ?role=crew&lang=bn in the URL wins (handy for demos and screenshots), then the saved choice.
const stored = (k, d) => {
  const q = new URLSearchParams(window.location.search).get(k.replace("nh.", ""));
  if (q) return q;
  try { return localStorage.getItem(k) || d; } catch { return d; }
};

function useHashRoute() {
  const [hash, setHash] = useState(window.location.hash || "#/");
  useEffect(() => {
    const on = () => setHash(window.location.hash || "#/");
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const m = hash.match(/^#\/dma\/([A-Za-z0-9-]+)/);
  return m ? { name: "dma", id: m[1] } : { name: "queue" };
}

export default function App() {
  const [lang, setLangState] = useState(() => stored("nh.lang", "en"));
  const [role, setRoleState] = useState(() => stored("nh.role", "coordinator"));
  const setLang = (v) => { setLangState(v); try { localStorage.setItem("nh.lang", v); } catch { /* private mode */ } };
  const setRole = (v) => { setRoleState(v); try { localStorage.setItem("nh.role", v); } catch { /* private mode */ } };
  const i18n = useMemo(() => makeI18n(lang), [lang]);
  const route = useHashRoute();
  const queue = usePoll(api.queue, 10000);
  const offline = queue.error && queue.data;

  useEffect(() => { document.documentElement.lang = lang; }, [lang]);

  let body;
  if (!queue.data && queue.error) body = <ErrorPanel error={queue.error} onRetry={queue.reload} />;
  else if (!queue.data) body = <p className="p-10 text-xl text-quiet">{i18n.t("loading")}</p>;
  else if (route.name === "dma") body = <EvidenceView id={route.id} queue={queue.data} role={role} onChanged={queue.reload} />;
  else if (role === "crew") body = <CrewView queue={queue.data} onChanged={queue.reload} />;
  else if (role === "analyst") body = <AnalystView queue={queue.data} onChanged={queue.reload} />;
  else body = <QueueView queue={queue.data} />;

  return (
    <I18nContext.Provider value={i18n}>
      <div className="flex min-h-screen flex-col bg-paper text-ink">
        <Header queue={queue.data} offline={offline} role={role} setRole={setRole} lang={lang} setLang={setLang} />
        <Banners queue={queue.data} />
        {body}
      </div>
    </I18nContext.Provider>
  );
}
