import { ArrowRight, ShieldCheck } from "lucide-react";
import { Card, Spinner } from "@/components/ui";
import { cn, formatPrice } from "@/lib/utils";
import type { PaymentGateway } from "@/types";

const GATEWAYS: Record<PaymentGateway, { name: string; hint: string; mark: string; markClass: string }> = {
  click: { name: "Click", hint: "Click ilovasi yoki Uzcard/Humo karta", mark: "C", markClass: "bg-sky-600" },
  payme: { name: "Payme", hint: "Payme ilovasi yoki Uzcard/Humo karta", mark: "P", markClass: "bg-teal-600" },
};

export interface GatewayOptionsProps {
  providers: PaymentGateway[];
  amount: number;
  /** Gateway whose redirect is being prepared; every option is disabled meanwhile. */
  redirecting: PaymentGateway | null;
  onSelect: (provider: PaymentGateway) => void;
}

/** Real checkout: one button per configured gateway; the buyer pays on the gateway's own page. */
export function GatewayOptions({ providers, amount, redirecting, onSelect }: GatewayOptionsProps) {
  const names = providers.map((provider) => GATEWAYS[provider].name).join(" yoki ");
  return (
    <Card>
      <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">To'lov usulini tanlang</h2>
      <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
        {formatPrice(amount)} to'lov {names} sahifasida amalga oshiriladi. To'lovdan so'ng shu yerga qaytasiz va kurs darhol ochiladi.
      </p>
      <ul className="mt-5 grid gap-3 sm:grid-cols-2">
        {providers.map((provider) => {
          const gateway = GATEWAYS[provider];
          const busy = redirecting === provider;
          return (
            <li key={provider}>
              <button
                type="button"
                onClick={() => onSelect(provider)}
                disabled={redirecting !== null}
                aria-busy={busy}
                className="ok-focus group flex w-full items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 text-left transition hover:border-primary-300 hover:bg-primary-50/60 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900/60 dark:hover:border-primary-700 dark:hover:bg-primary-950/40"
              >
                <span
                  className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-lg font-bold text-white", gateway.markClass)}
                  aria-hidden="true"
                >
                  {gateway.mark}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block font-semibold text-slate-900 dark:text-slate-100">
                    {busy ? "Yo'naltirilmoqda..." : `${gateway.name} orqali to'lash`}
                  </span>
                  <span className="block text-xs text-slate-500 dark:text-slate-400">{gateway.hint}</span>
                </span>
                {busy ? (
                  <Spinner size="sm" />
                ) : (
                  <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-primary-500" aria-hidden="true" />
                )}
              </button>
            </li>
          );
        })}
      </ul>
      <p className="mt-4 flex items-start gap-2 text-xs text-slate-500 dark:text-slate-400">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" aria-hidden="true" />
        Karta ma'lumotlaringiz OnlineKurs'ga yuborilmaydi: ular faqat to'lov tizimining himoyalangan sahifasida kiritiladi.
      </p>
    </Card>
  );
}
