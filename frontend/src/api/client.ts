import type {
  Action,
  Candidate,
  Dashboard,
  DealSummary,
  DealView,
  Decision,
  DemoSession,
  InboxMessage,
  IncomingEmail,
  IngestAccepted,
  JobStatus,
  Match,
  Reply,
} from "./types";

const PAGE = 100;
const MAX_PAGES = 10;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly details: string[],
  ) {
    super(details[0] ?? `Request failed (${status})`);
  }

  /** The deal moved on, or someone already reviewed the action. */
  get isConflict() {
    return this.status === 409;
  }

  static async from(response: Response) {
    const payload = await response.json().catch(() => null);
    return new ApiError(response.status, readDetails(payload?.detail));
  }
}

export class ApiClient {
  constructor(
    private readonly token: string,
    private readonly onUnauthorized: () => void,
  ) {}

  static async aiMode(): Promise<"scripted" | "live" | "unknown"> {
    const response = await fetch("/api/health", { cache: "no-store" });
    if (!response.ok) throw await ApiError.from(response);
    const mode: unknown = (await response.json())?.ai_mode;
    return mode === "live" || mode === "scripted" ? mode : "unknown";
  }

  /** The demo key is used for this one call and is not kept. */
  static async createSession(demoKey: string): Promise<DemoSession> {
    const headers = demoKey ? { "X-Demo-Key": demoKey } : undefined;
    const response = await fetch("/api/demo/sessions", { method: "POST", headers });
    if (!response.ok) throw await ApiError.from(response);
    return response.json();
  }

  dashboard = () => this.get<Dashboard>("/dashboard");
  creators = () => this.get<Candidate[]>("/creators");
  recovery = () => this.get<DealSummary[]>("/recovery");
  deal = (id: string) => this.get<DealView>(`/deals/${id}`);
  matches = (id: string) => this.get<Match[]>(`/deals/${id}/matches`);
  job = (id: string) => this.get<JobStatus>(`/jobs/${id}`);
  deals = () => this.pages<DealSummary>("/deals");
  inbox = () => this.pages<InboxMessage>("/messages");

  ingest = (email: IncomingEmail) => this.post<IngestAccepted>("/inbox/ingest", email);
  reply = (dealId: string, reply: Reply) =>
    this.post<IngestAccepted>(`/deals/${dealId}/reply`, reply);
  recover = (dealId: string) => this.post<IngestAccepted>(`/deals/${dealId}/recover`);
  negotiate = (dealId: string) => this.post<IngestAccepted>(`/deals/${dealId}/negotiate`);
  approve = (actionId: string, decision: Decision) =>
    this.post<Action>(`/actions/${actionId}/approve`, decision);
  reject = (actionId: string, decision: Decision) =>
    this.post<Action>(`/actions/${actionId}/reject`, decision);

  private get<T>(path: string) {
    return this.request<T>("GET", path);
  }

  private post<T>(path: string, body?: unknown) {
    return this.request<T>("POST", path, body);
  }

  /** List endpoints cap a page at 100 rows. */
  private async pages<T>(path: string) {
    const rows: T[] = [];
    for (let page = 0; page < MAX_PAGES; page++) {
      const batch = await this.get<T[]>(`${path}?limit=${PAGE}&offset=${page * PAGE}`);
      rows.push(...batch);
      if (batch.length < PAGE) break;
    }
    return rows;
  }

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { Authorization: `Bearer ${this.token}` };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const response = await fetch(`/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (response.status === 401) this.onUnauthorized();
    if (!response.ok) throw await ApiError.from(response);
    return response.json();
  }
}

/** FastAPI sends a string, a list of blockers, or validation objects. */
export function readDetails(detail: unknown): string[] {
  if (typeof detail === "string") return [detail];
  if (!Array.isArray(detail)) return [];
  return detail.map((item) =>
    typeof item === "string" ? item : String(item?.msg ?? JSON.stringify(item)),
  );
}

/** Lines to show the user for any thrown value. */
export function describeError(error: unknown): string[] {
  if (!error) return [];
  const details = error instanceof ApiError ? error.details : [];
  return details.length ? details : ["The server could not be reached. Try again."];
}
