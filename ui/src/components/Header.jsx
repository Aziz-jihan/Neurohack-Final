import { useI18n } from "../lib/i18n.jsx";
import { HatchSwatch, Logo, ReviewDash, SolidLine } from "./Marks.jsx";

function Segmented({ label, options, value, onChange, small }) {
  return (
    <div role="group" aria-label={label} className="flex overflow-hidden rounded-md border-2 border-ink">
      {options.map((o, i) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onChange(o.value)}
          className={`min-h-11 ${small ? "px-3 text-[15px]" : "px-4 text-[17px]"} ${i ? "border-l-2 border-ink" : ""} ${
            value === o.value ? "bg-ink font-semibold text-paper" : "bg-transparent text-ink hover:bg-frost"} ${o.className || ""}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function LangToggle({ lang, setLang, small }) {
  const { t } = useI18n();
  return (
    <Segmented label={t("language")} value={lang} onChange={setLang} small={small}
      options={[{ value: "en", label: "EN" }, { value: "bn", label: "বাংলা", className: "text-[19px]" }]} />
  );
}

export function StatusLine({ queue, offline }) {
  const { t, stamp, digits } = useI18n();
  const n = queue?.degraded_dmas?.length || 0;
  return (
    <div className="flex flex-1 flex-wrap items-center gap-5 text-xl">
      <span className="num font-semibold">{queue ? stamp(queue.data_as_of) : "–"}</span>
      {offline ? (
        <span className="flex items-center gap-2 font-semibold text-signal"><ReviewDash />{t("offline")}</span>
      ) : queue?.read_only ? (
        <span className="flex items-center gap-2 font-semibold text-signal"><ReviewDash />{t("readOnly")}</span>
      ) : queue?.ranker_mode === "fallback" ? (
        <span className="flex items-center gap-2 font-semibold"><ReviewDash />{t("backupRanking")}</span>
      ) : n ? (
        <span className="flex items-center gap-2 font-semibold"><HatchSwatch />{n === 1 ? t("feedDelayed") : t("feedsDelayed", { n: digits(n) })}</span>
      ) : queue ? (
        <span className="flex items-center gap-2 text-quiet"><SolidLine />{t("allLive")}</span>
      ) : null}
    </div>
  );
}

export default function Header({ queue, offline, role, setRole, lang, setLang }) {
  const { t } = useI18n();
  return (
    <header className="flex flex-wrap items-center gap-x-8 gap-y-3 border-b-2 border-ink px-6 py-4 lg:px-10 lg:py-5">
      <a href="#/" className="flex items-center gap-3.5 text-ink no-underline">
        <Logo />
        <span className="wide text-[28px] font-bold leading-none">{t("app")}</span>
      </a>
      <StatusLine queue={queue} offline={offline} />
      <Segmented label={t("viewAs")} value={role} onChange={setRole}
        options={[{ value: "coordinator", label: t("coordinator") }, { value: "crew", label: t("crewLead") }, { value: "analyst", label: t("analyst") }]} />
      <LangToggle lang={lang} setLang={setLang} />
    </header>
  );
}
