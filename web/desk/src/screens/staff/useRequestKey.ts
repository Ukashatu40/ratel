import { useCallback, useRef } from "react";
import { newIdempotencyKey } from "../../lib/api";

// The same request sent again (a retry after a lost reply) keeps its key, so it cannot add an account or issue a code
// twice. Once the person changes what they ask for, it is a new request with a new key.
export function useRequestKey(): (asked: unknown) => string {
  const last = useRef<{ asked: string; key: string } | null>(null);
  return useCallback((asked) => {
    const text = JSON.stringify(asked);
    if (last.current?.asked !== text) last.current = { asked: text, key: newIdempotencyKey() };
    return last.current.key;
  }, []);
}
