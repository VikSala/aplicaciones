import type {MetricsEnvelope, SyncStatus} from './api';

type Update = {id: string; m: MetricsEnvelope; s: SyncStatus} | null;

/** The worker creates new observed_at timestamps for new snapshots.
 * Keep the same object identity when the 12-second poll returns unchanged data,
 * and never downgrade a view to an older response from an overlapping fetch.
 */
export function mergeMetrics(previous: Record<string, MetricsEnvelope>, updates: Update[]) {
  let next = previous;
  for (const item of updates) {
    if (!item) continue;
    const existing = next[item.id];
    const incoming = item.m;
    if (existing && existing.observed_at === incoming.observed_at &&
        Boolean(existing.metrics) === Boolean(incoming.metrics)) continue;
    if (existing?.observed_at && (!incoming.observed_at || incoming.observed_at < existing.observed_at)) continue;
    if (next === previous) next = {...previous};
    next[item.id] = incoming;
  }
  return next;
}

export function mergeStatuses(previous: Record<string, SyncStatus>, updates: Update[]) {
  let next = previous;
  for (const item of updates) {
    if (!item) continue;
    const existing = next[item.id];
    const incoming = item.s;
    if (existing && existing.state === incoming.state &&
        existing.error_code === incoming.error_code && existing.ended_at === incoming.ended_at) continue;
    if (existing?.ended_at && incoming.ended_at && incoming.ended_at < existing.ended_at) continue;
    if (next === previous) next = {...previous};
    next[item.id] = incoming;
  }
  return next;
}
