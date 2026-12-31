export type AuditEvent = {
  id: number;
  at: string;
  actor: string;
  action: string;
  target: string | null;
  reason: string | null;
  correlation_id: string | null;
};

export type AuditPage = {
  events: AuditEvent[];
  next_before_id: number | null;
};

function merge(newer: AuditEvent[], older: AuditEvent[]) {
  const byId = new Map(older.map((event) => [event.id, event]));
  for (const event of newer) byId.set(event.id, event);
  return [...byId.values()].sort((a, b) => b.id - a.id);
}

export function appendAudit(current: AuditPage, older: AuditPage): AuditPage {
  return {
    events: merge(current.events, older.events),
    next_before_id: older.next_before_id,
  };
}

export async function refreshAudit(
  current: AuditPage,
  fetchPage: (before?: number) => Promise<AuditPage>,
): Promise<AuditPage> {
  let page = await fetchPage();
  const head = current.events[0]?.id;
  if (head === undefined) return page;

  // IDs are shared by workspaces. Follow the server cursor, never infer an ID.
  const fresh = [...page.events];
  let pages = 1;
  while (page.next_before_id !== null && page.next_before_id > head) {
    // Keep a continuous window. Resume large gaps via Load older events.
    if (pages >= 3)
      return { events: fresh, next_before_id: page.next_before_id };
    pages++;
    const before = page.next_before_id;
    page = await fetchPage(before);
    if (page.next_before_id !== null && page.next_before_id >= before)
      throw new Error("Audit pagination did not advance.");
    fresh.push(...page.events);
  }
  const oldest = current.events[current.events.length - 1].id;
  return {
    events: merge(fresh, current.events),
    next_before_id:
      page.next_before_id === null || page.next_before_id < oldest
        ? page.next_before_id
        : current.next_before_id,
  };
}
