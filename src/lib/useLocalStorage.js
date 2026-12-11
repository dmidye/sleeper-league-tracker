import { useEffect, useState } from 'react';

/** State that survives a restart. Storage can throw (private mode); the app works without it. */
export function useLocalStorage(key, initial) {
  const [value, setValue] = useState(() => {
    try {
      const raw = localStorage.getItem(key);
      return raw == null ? initial : JSON.parse(raw);
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* not persisted; fine */
    }
  }, [key, value]);
  return [value, setValue];
}
