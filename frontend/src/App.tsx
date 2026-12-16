import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiClient, createClientEventId } from "./api/client";
import { type WarmupResult, warmupBackendHealth } from "./api/warmup";
import { getTranslations } from "./i18n";

export function App() {
  const t = useMemo(() => getTranslations("es-CO"), []);
  const apiClient = useMemo(() => new ApiClient(), []);
  const [sampleClientEventId] = useState<string>(() => createClientEventId());
  const [warmup, setWarmup] = useState<WarmupResult>({
    status: "warming",
    service: null,
    environment: null
  });

  const runWarmup = useCallback(async () => {
    setWarmup((previous) => ({
      ...previous,
      status: "warming"
    }));
    const result = await warmupBackendHealth(apiClient);
    setWarmup(result);
  }, [apiClient]);

  useEffect(() => {
    void runWarmup();
  }, [runWarmup]);

  const statusText =
    warmup.status === "ready"
      ? t.statusReady
      : warmup.status === "warming"
        ? t.statusWarming
        : t.statusUnavailable;

  const statusBadgeClass =
    warmup.status === "ready"
      ? "bg-emerald-100 text-emerald-900 border-emerald-300"
      : warmup.status === "warming"
        ? "bg-amber-100 text-amber-900 border-amber-300"
        : "bg-slate-200 text-slate-800 border-slate-300";

  const modules = [
    { title: t.identityModuleTitle, summary: t.identityModuleSummary },
    { title: t.productionModuleTitle, summary: t.productionModuleSummary },
    { title: t.inventoryModuleTitle, summary: t.inventoryModuleSummary },
    { title: t.financeModuleTitle, summary: t.financeModuleSummary }
  ];

  return (
    <main className="mx-auto max-w-4xl px-6 py-10">
      <header className="rounded-2xl border border-emerald-900/15 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-emerald-950">
              {t.appTitle}
            </h1>
            <p className="mt-1 text-sm text-slate-600">{t.appSubtitle}</p>
          </div>
          <div className="flex items-center gap-3">
            <span
              className={`inline-flex items-center rounded-full border px-3 py-1 text-xs font-medium ${statusBadgeClass}`}
            >
              {t.backendStatusLabel}: {statusText}
            </span>
            {warmup.status === "unavailable" ? (
              <button
                type="button"
                onClick={() => void runWarmup()}
                className="rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-900"
              >
                {t.retryWarmupAction}
              </button>
            ) : null}
          </div>
        </div>
        <p className="mt-4 text-xs text-slate-500">
          {t.idempotencyLabel}: <code className="font-mono">{sampleClientEventId}</code>
        </p>
      </header>

      <section className="mt-8">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-500">
          {t.modulesHeading}
        </h2>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          {modules.map((item) => (
            <article
              key={item.title}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <h3 className="text-base font-semibold text-slate-900">{item.title}</h3>
              <p className="mt-1.5 text-sm text-slate-600">{item.summary}</p>
            </article>
          ))}
        </div>
      </section>
    </main>
  );
}
