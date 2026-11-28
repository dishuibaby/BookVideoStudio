import { resolve } from 'node:path';
import { normalizePath } from 'vite';

const entryModules = new Set(['main.jsx', 'App.jsx']);
const pureModules = new Set(['jianyingOptions.js', 'projectMerge.js', 'providerModels.js', 'recordingAlignment.js', 'subtitleTiming.js', 'taskLabels.js', 'taskStatus.js']);
const isPage = (id) => id.startsWith('pages/');
const isComponent = (id) => id.startsWith('components/');

function dependencyPath(graph, source, forbidden) {
  const seen = new Set([source]);
  const paths = [[source]];
  for (const path of paths) {
    for (const target of graph.get(path.at(-1)) ?? []) {
      if (seen.has(target)) continue;
      const next = [...path, target];
      if (forbidden(target)) return next;
      seen.add(target);
      paths.push(next);
    }
  }
  return null;
}

export function checkModuleBoundaries(graph) {
  for (const [source, imports] of graph) {
    for (const target of imports) {
      if (entryModules.has(target) && !entryModules.has(source)) {
        throw new Error(`${source} imports application entry ${target}`);
      }
    }
  }

  const checked = new Set();
  const stack = [];
  function visit(source) {
    if (checked.has(source)) return;
    const start = stack.indexOf(source);
    if (start !== -1) {
      throw new Error(`Frontend import cycle: ${[...stack.slice(start), source].join(' -> ')}`);
    }
    stack.push(source);
    for (const target of graph.get(source) ?? []) visit(target);
    stack.pop();
    checked.add(source);
  }

  for (const source of graph.keys()) visit(source);
  for (const source of graph.keys()) {
    if (isComponent(source) || source === 'api.js') {
      const path = dependencyPath(graph, source, isPage);
      if (path) throw new Error(`${source} imports page: ${path.join(' -> ')}`);
    }
    if (pureModules.has(source)) {
      const path = dependencyPath(graph, source, (target) => target === 'api.js' || isComponent(target) || isPage(target));
      if (path) throw new Error(`${source} imports UI or transport module: ${path.join(' -> ')}`);
    }
  }
}

export function studioModuleBoundaries() {
  let srcPrefix;
  return {
    name: 'studio-module-boundaries',
    apply: 'build',
    configResolved(config) {
      srcPrefix = `${normalizePath(resolve(config.root, 'src'))}/`;
    },
    buildEnd(error) {
      if (error) return;
      const localId = (id) => id.startsWith(srcPrefix) && /\.[cm]?[jt]sx?$/.test(id) ? id.slice(srcPrefix.length) : null;
      const graph = new Map();
      for (const id of this.getModuleIds()) {
        const source = localId(id);
        if (!source) continue;
        const { importedIds, dynamicallyImportedIds } = this.getModuleInfo(id);
        graph.set(source, [...importedIds, ...dynamicallyImportedIds].map(localId).filter(Boolean));
      }
      checkModuleBoundaries(graph);
    },
  };
}
