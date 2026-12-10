import { api } from "./client";
import type { CheckoutRedirect, Enrollment, Payment, PaymentCreatePayload, PaymentGateway, PaymentProviders } from "@/types";

export const enrollmentsApi = {
  mine: async (): Promise<Enrollment[]> => (await api.get<Enrollment[]>("/me/enrollments")).data,
};

export const paymentsApi = {
  mine: async (): Promise<Payment[]> => (await api.get<Payment[]>("/me/payments")).data,

  /** 409 if already enrolled, 400 if the course is free (use coursesApi.enroll). */
  create: async (payload: PaymentCreatePayload): Promise<Payment> =>
    (await api.post<Payment>("/payments", payload)).data,

  /** One of the current user's payments (403 for someone else's). The return page polls it. */
  get: async (id: number): Promise<Payment> => (await api.get<Payment>(`/payments/${id}`)).data,

  /** Which gateways are configured and whether the test checkout is on. Public. */
  providers: async (): Promise<PaymentProviders> => (await api.get<PaymentProviders>("/payments/providers")).data,

  /** Points a pending payment at Click/Payme; redirect the browser to `redirect_url`. */
  checkout: async (id: number, provider: PaymentGateway): Promise<CheckoutRedirect> =>
    (await api.post<CheckoutRedirect>(`/payments/${id}/checkout`, { provider })).data,

  /** Test checkout (only when `test_mode`): marks the payment paid and creates the enrollment. Idempotent. */
  confirm: async (id: number): Promise<Payment> => (await api.post<Payment>(`/payments/${id}/confirm`)).data,

  cancel: async (id: number): Promise<Payment> => (await api.post<Payment>(`/payments/${id}/cancel`)).data,
};
