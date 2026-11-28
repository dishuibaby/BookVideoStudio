const same = (a, b) => a === b || JSON.stringify(a) === JSON.stringify(b);
const object = (value) => value && typeof value === 'object' && !Array.isArray(value);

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

export function applyProjectValue(root, [key, ...rest], value) {
  if (key === undefined) return value;
  if (Array.isArray(root)) {
    return root.map((item) => item.id === key ? applyProjectValue(item, rest, value) : item);
  }
  return { ...root, [key]: applyProjectValue(root?.[key], rest, value) };
}
