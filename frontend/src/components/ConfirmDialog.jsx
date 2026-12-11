import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';

const ConfirmContext = createContext(null);

export const useConfirm = () => useContext(ConfirmContext);

export function ConfirmProvider({ children }) {
  const [request, setRequest] = useState(null);
  const dialog = useRef(null);
  const pending = useRef(null);
  const confirm = useCallback((message, options = {}) => new Promise((resolve) => {
    if (pending.current) {
      resolve(false);
      return;
    }
    pending.current = resolve;
    setRequest({ message, ...options });
  }), []);

  useEffect(() => {
    if (request && !dialog.current.open) dialog.current.showModal();
  }, [request]);

  const finish = (accepted) => {
    const resolve = pending.current;
    pending.current = null;
    if (dialog.current.open) dialog.current.close();
    setRequest(null);
    resolve?.(accepted);
  };

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      <dialog ref={dialog} aria-labelledby="workbench-confirm-title" aria-describedby="workbench-confirm-message"
        onCancel={(event) => { event.preventDefault(); finish(false); }}
        className="fixed inset-0 m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-md overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 text-slate-800 shadow-xl backdrop:bg-slate-950/45">
        <h2 id="workbench-confirm-title" className="text-base font-bold">{request?.title || '请确认操作'}</h2>
        <p id="workbench-confirm-message" className="mt-3 whitespace-pre-wrap text-sm leading-6 text-slate-600">{request?.message}</p>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <button type="button" autoFocus className="wb-btn-secondary" onClick={() => finish(false)}>取消</button>
          {request?.alternateLabel ? (
            <button type="button" className="wb-btn-secondary" onClick={() => finish('alternate')}>{request.alternateLabel}</button>
          ) : null}
          <button type="button" className={request?.danger ? 'wb-btn-danger' : 'wb-btn-primary'} onClick={() => finish(true)}>
            {request?.confirmLabel || '确定'}
          </button>
        </div>
      </dialog>
    </ConfirmContext.Provider>
  );
}
