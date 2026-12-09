import { useCallback, useEffect, useState } from 'react';

const STORAGE_KEY = 'bingvbox_auto_save';
const SYNC_EVENT = 'bingvbox-auto-save-change';

function readAutoSavePref() {
  try {
    return window.localStorage.getItem(STORAGE_KEY) !== '0';
  } catch {
    return true;
  }
}

export function useAutoSavePreference() {
  const [enabled, setEnabledState] = useState(readAutoSavePref);

  useEffect(() => {
    const sync = () => setEnabledState(readAutoSavePref());
    window.addEventListener(SYNC_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(SYNC_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);

  const setEnabled = useCallback((nextValue) => {
    const val = typeof nextValue === 'function' ? nextValue(readAutoSavePref()) : Boolean(nextValue);
    try {
      window.localStorage.setItem(STORAGE_KEY, val ? '1' : '0');
    } catch {
      // ignore storage errors
    }
    setEnabledState(val);
    window.dispatchEvent(new Event(SYNC_EVENT));
  }, []);

  return [enabled, setEnabled];
}
