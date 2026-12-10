import { useQuery, useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { Clock, Receipt, RefreshCw, RotateCcw, SearchX, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { getErrorMessage, paymentsApi, queryKeys } from "@/api";
import { ErrorFallback } from "@/components/guards";
import { PageHeader } from "@/components/layout";
import { Alert, Button, Card, EmptyState, Skeleton, Spinner, buttonClassName } from "@/components/ui";
import { useDocumentTitle } from "@/hooks/useDocumentTitle";
import { formatPrice, providerLabel } from "@/lib/utils";
import type { Payment } from "@/types";
import { CheckoutSuccess } from "./components/CheckoutSuccess";

/** How often to ask the backend whether the gateway has settled the payment. */
const POLL_MS = 2500;
/** After this long without confirmation, stop polling and explain what to do. */
const WAIT_LIMIT_MS = 90_000;

function statusOf(error: unknown): number | undefined {
  return isAxiosError(error) ? error.response?.status : undefined;
}

function PendingCard({ payment, waitedTooLong, onRecheck }: { payment: Payment; waitedTooLong: boolean; onRecheck: () => void }) {
  if (waitedTooLong) {
    return (
      <Card className="mx-auto max-w-xl space-y-5">
        <Alert tone="warning" title="To'lov hali tasdiqlanmadi" icon={<Clock className="h-5 w-5" />}>
          Agar pul yechilgan bo'lsa, kurs bir necha daqiqada avtomatik ochiladi. Holatni "To'lovlarim" sahifasida kuzatishingiz mumkin.
        </Alert>
        <div className="flex flex-col gap-3 sm:flex-row">
          <Button variant="primary" onClick={onRecheck} leftIcon={<RefreshCw className="h-4 w-4" aria-hidden="true" />}>
            Qayta tekshirish
          </Button>
          <Link to={`/checkout/${payment.course.slug}`} className={buttonClassName({ variant: "outline" })}>
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
            Qaytadan to'lash
          </Link>
          <Link to="/payments" className={buttonClassName({ variant: "ghost" })}>
            <Receipt className="h-4 w-4" aria-hidden="true" />
            To'lovlarim
          </Link>
        </div>
      </Card>
    );
  }
  return (
    <Card className="mx-auto max-w-xl text-center">
      <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-full bg-primary-50 dark:bg-primary-950/60">
        <Spinner size="lg" />
      </div>
      <h2 className="mt-5 text-xl font-semibold text-slate-900 dark:text-slate-100" aria-live="polite">
        To'lov tasdiqlanmoqda...
      </h2>
      <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
        {payment.provider ? `${providerLabel(payment.provider)} to'lovni tasdiqlashi` : "To'lov tizimi tasdiqlashi"} bilan{" "}
        <span className="font-medium text-slate-900 dark:text-slate-100">{payment.course.title}</span> kursi avtomatik ochiladi. Sahifani yopmang.
      </p>
      <p className="mt-4 text-sm tabular-nums text-slate-500 dark:text-slate-400">
        №{payment.id} · {formatPrice(payment.amount)}
      </p>
    </Card>
  );
}

function ClosedCard({ payment }: { payment: Payment }) {
  const refunded = payment.status === "refunded";
  return (
    <EmptyState
      icon={<XCircle className="h-7 w-7" aria-hidden="true" />}
      title={refunded ? "To'lov qaytarilgan" : "To'lov amalga oshmadi"}
      description={
        refunded
          ? `№${payment.id} raqamli to'lov uchun pul qaytarilgan, kursga kirish yopilgan.`
          : `№${payment.id} raqamli to'lov bekor qilingan. Pul yechilmagan bo'lsa, qaytadan urinib ko'ring.`
      }
      action={
        <div className="flex flex-col gap-3 sm:flex-row">
          <Link to={refunded ? `/courses/${payment.course.slug}` : `/checkout/${payment.course.slug}`} className={buttonClassName({ variant: "gradient" })}>
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
            {refunded ? "Kurs sahifasi" : "Qaytadan to'lash"}
          </Link>
          <Link to="/payments" className={buttonClassName({ variant: "outline" })}>
            <Receipt className="h-4 w-4" aria-hidden="true" />
            To'lovlarim
          </Link>
        </div>
      }
    />
  );
}

/** Where Click/Payme send the buyer back: waits for the gateway's callback to settle the payment. */
export default function PaymentStatusPage() {
  const { id = "" } = useParams<{ id: string }>();
  const paymentId = Number(id);
  const validId = Number.isInteger(paymentId) && paymentId > 0;
  const queryClient = useQueryClient();
  const [waitedTooLong, setWaitedTooLong] = useState(false);
  const [waitRound, setWaitRound] = useState(0);
  useDocumentTitle("To'lov holati");

  const query = useQuery({
    queryKey: queryKeys.payment(paymentId),
    queryFn: () => paymentsApi.get(paymentId),
    enabled: validId,
    retry: (failures, error) => ![403, 404].includes(statusOf(error) ?? 0) && failures < 2,
    refetchInterval: (q) => (q.state.data?.status === "pending" && !waitedTooLong ? POLL_MS : false),
  });
  const payment = query.data;
  const status = payment?.status;

  useEffect(() => {
    if (status !== "pending") return;
    const timer = window.setTimeout(() => setWaitedTooLong(true), WAIT_LIMIT_MS);
    return () => window.clearTimeout(timer);
  }, [status, waitRound]);

  const courseSlug = payment?.course.slug;
  useEffect(() => {
    if (status !== "paid" || !courseSlug) return;
    // Access changed: refresh everything that shows enrollments or the course's has_access flag.
    void queryClient.invalidateQueries({ queryKey: queryKeys.enrollments });
    void queryClient.invalidateQueries({ queryKey: queryKeys.course(courseSlug) });
  }, [status, courseSlug, queryClient]);

  const recheck = () => {
    setWaitedTooLong(false);
    setWaitRound((round) => round + 1);
    void query.refetch();
  };

  const breadcrumbs = [{ label: "To'lovlarim", to: "/payments" }, { label: validId ? `№${paymentId}` : "To'lov" }];
  const errorStatus = statusOf(query.error);

  if (!validId || errorStatus === 404 || errorStatus === 403) {
    return (
      <div className="animate-in">
        <PageHeader title="To'lov holati" breadcrumbs={breadcrumbs} />
        <EmptyState
          icon={<SearchX className="h-7 w-7" aria-hidden="true" />}
          title="To'lov topilmadi"
          description={errorStatus === 403 ? "Bu to'lov boshqa foydalanuvchiga tegishli." : "Bunday to'lov mavjud emas."}
          action={
            <Link to="/payments" className={buttonClassName()}>
              To'lovlarim
            </Link>
          }
        />
      </div>
    );
  }

  if (query.isPending) {
    return (
      <div className="animate-in">
        <PageHeader title="To'lov holati" breadcrumbs={breadcrumbs} />
        <Card className="mx-auto max-w-xl space-y-4" aria-hidden="true">
          <Skeleton className="mx-auto h-16 w-16 rounded-full" />
          <Skeleton className="mx-auto h-6 w-56" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="mx-auto h-4 w-40" />
        </Card>
      </div>
    );
  }

  if (query.isError || !payment) {
    return <ErrorFallback message={getErrorMessage(query.error)} onRetry={() => query.refetch()} />;
  }

  return (
    <div className="animate-in">
      <PageHeader title={payment.status === "paid" ? "To'lov yakunlandi" : "To'lov holati"} breadcrumbs={breadcrumbs} />
      {payment.status === "paid" && <CheckoutSuccess payment={payment} />}
      {payment.status === "pending" && <PendingCard payment={payment} waitedTooLong={waitedTooLong} onRecheck={recheck} />}
      {(payment.status === "failed" || payment.status === "refunded") && <ClosedCard payment={payment} />}
    </div>
  );
}
