const object = (value) => value && typeof value === 'object' && !Array.isArray(value);

function same(a, b) {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    for (let index = 0; index < a.length; index++) {
      if (!same(a[index] ?? null, b[index] ?? null)) return false;
    }
    return true;
  }
  if (!object(a) || !object(b)) return false;
  const keys = Object.keys(a).filter((key) => a[key] !== undefined);
  const otherKeys = Object.keys(b).filter((key) => b[key] !== undefined);
  return keys.length === otherKeys.length
    && keys.every((key) => Object.hasOwn(b, key) && same(a[key], b[key]));
}

export function mergeProjectEdit(base, local, remote) {
  const conflicts = [];
  function merge(before, editing, saved, path) {
    if (same(before, editing)) return saved;
    if (same(before, saved) || same(editing, saved)) return editing;
    if (object(before) && object(editing) && object(saved)) {
      return Object.fromEntries([...new Set([...Object.keys(saved), ...Object.keys(editing)])].map((key) => [
        key, merge(before[key], editing[key], saved[key], [...path, key]),
      ]));
    }
    if (path.length === 1 && path[0] === 'shots' && [before, editing, saved].every(Array.isArray)) {
      const ids = (shots) => shots.map((shot) => shot.id);
      if (same(ids(before), ids(editing)) && same(ids(editing), ids(saved))) {
        return saved.map((shot, index) => merge(before[index], editing[index], shot, [...path, shot.id]));
      }
    }
    conflicts.push({ path, remote: saved });
    return editing;
  }
  const project = merge(base, local, remote, []);
  return { project: same(project, remote) ? remote : project, conflicts };
}

export function getProjectPathValue(root, path) {
  return path.reduce((value, key) => Array.isArray(value)
    ? value.find((item) => item?.id === key) : value?.[key], root);
}

function unresolvedConflicts(local, conflicts) {
  const pending = conflicts.filter(({ path, remote }) => !same(remote, getProjectPathValue(local, path)));
  return pending.filter(({ path }) => !pending.some(({ path: parent }) =>
    parent.length < path.length && parent.every((key, index) => key === path[index])));
}

export function updateProjectLocal(state, local) {
  return {
    ...state,
    local: same(local, state.base) ? state.base : local,
    conflicts: unresolvedConflicts(local, state.conflicts),
  };
}

export function saveProjectOnce(pending, snapshot, submit) {
  if (pending.has(snapshot)) return pending.get(snapshot);
  const request = Promise.resolve().then(submit).finally(() => pending.delete(snapshot));
  pending.set(snapshot, request);
  return request;
}

export function isCurrentProjectSnapshot(fresh, current) {
  return Boolean(fresh?.id && fresh.id === current?.id && typeof fresh.updated === 'string'
    && fresh.updated && !(fresh.updated < current.updated));
}

export function rebaseProjectEdit(state, fresh, sent = null) {
  if (!isCurrentProjectSnapshot(fresh, state.base)) return state;
  if (!sent && fresh?.updated === state.base?.updated) return state;
  const merged = mergeProjectEdit(sent || state.base, state.local, fresh);
  const previous = sent ? [] : state.conflicts.map((item) => ({
    ...item, remote: getProjectPathValue(fresh, item.path),
  }));
  const conflictsByField = new Map([...previous, ...merged.conflicts].map((item) => [JSON.stringify(item.path), item]));
  return { base: fresh, local: merged.project, conflicts: unresolvedConflicts(merged.project, [...conflictsByField.values()]) };
}

export function resolveProjectEdit(state, useRemote, path) {
  const selected = path ? state.conflicts.filter((item) => same(item.path, path)) : state.conflicts;
  if (!selected.length) return state;
  const local = useRemote
    ? selected.reduce((project, item) => applyProjectValue(project, item.path, item.remote), state.local)
    : state.local;
  const conflicts = state.conflicts.filter((item) => !selected.includes(item));
  return updateProjectLocal({ ...state, conflicts }, local);
}

export function applyProjectValue(root, [key, ...rest], value) {
  if (key === undefined) return value;
  if (Array.isArray(root)) {
    return root.map((item) => item.id === key ? applyProjectValue(item, rest, value) : item);
  }
  return { ...root, [key]: applyProjectValue(root?.[key], rest, value) };
}
