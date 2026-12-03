"use client";

import { useCallback, useSyncExternalStore } from "react";

const KEY = "nba-lab:parlay";
const EVENT = "nba-lab:parlay-change";
const EMPTY: string[] = [];
let cache: { raw: string | null; ids: string[] } = { raw: null, ids: EMPTY };

function read(): string[] {
  const raw = window.localStorage.getItem(KEY);
  if (raw !== cache.raw) {
    try {
      const parsed = raw ? JSON.parse(raw) : [];
      cache = { raw, ids: Array.isArray(parsed) ? parsed.filter((x) => typeof x === "string") : EMPTY };
    } catch {
      cache = { raw, ids: EMPTY };
    }
  }
  return cache.ids;
}

function write(ids: string[]) {
  window.localStorage.setItem(KEY, JSON.stringify(ids));
  window.dispatchEvent(new Event(EVENT));
}

function subscribe(callback: () => void) {
  window.addEventListener(EVENT, callback);
  window.addEventListener("storage", callback);
  return () => {
    window.removeEventListener(EVENT, callback);
    window.removeEventListener("storage", callback);
  };
}

/** Seleções da múltipla (ids de cards), guardadas no navegador. */
export function useParlay() {
  const ids = useSyncExternalStore(subscribe, read, () => EMPTY);
  const toggle = useCallback((id: string) => {
    const current = read();
    write(current.includes(id) ? current.filter((x) => x !== id) : [...current, id].slice(0, 12));
  }, []);
  const clear = useCallback(() => write([]), []);
  const remove = useCallback((id: string) => write(read().filter((x) => x !== id)), []);
  return { ids, toggle, clear, remove };
}
