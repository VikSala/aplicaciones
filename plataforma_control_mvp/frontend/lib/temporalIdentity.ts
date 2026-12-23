/** A temporal response is only valid for the exact control, filters and sync snapshot that requested it. */
export function temporalRequestKey(
  controlId: string,
  kind: 'ecommerce' | 'remote_work',
  snapshotTime: string | null,
  start: string,
  end: string,
  compare: 'previous' | 'year' | 'none',
  channel: 'all' | 'web' | 'manual',
): string {
  return JSON.stringify([controlId, kind, snapshotTime, start, end, compare, kind === 'ecommerce' ? channel : 'all']);
}

/** Prevents an old successful or failed response flashing for a new card / date / filter. */
export function currentTemporalState<T extends {key: string}>(key: string, state: T | null): T | null {
  return state?.key === key ? state : null;
}
