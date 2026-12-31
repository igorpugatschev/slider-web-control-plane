// Из protobuf оставляем только межфайловые ссылки на однозначные определения.
import { readFileSync } from 'node:fs';
import { fromBinary } from '@bufbuild/protobuf';
import { IndexSchema, SymbolRole } from '@scip-code/scip';

const index = fromBinary(IndexSchema, readFileSync('index.scip'));
const definitions = new Map(), references = [];
for (const doc of index.documents) {
  const names = new Map(doc.symbols.map(s => [s.symbol, s.displayName]));
  for (const occurrence of doc.occurrences) {
    const { symbol, symbolRoles, typedRange, range } = occurrence;
    if (!symbol || symbol.startsWith('local ')) continue;
    const line = typedRange?.value?.line ?? typedRange?.value?.startLine ?? range[0];
    if (!Number.isSafeInteger(line) || line < 0) continue;
    const point = { path: doc.relativePath, line: line + 1,
      column: (typedRange?.value?.startCharacter ?? range[1]) + 1 };
    if (symbolRoles & SymbolRole.Definition) {
      const name = names.get(symbol) || symbol.match(/([\w$]+)(?:\(\))?[.#]$/)?.[1];
      if (definitions.has(symbol)) definitions.set(symbol, null);
      else definitions.set(symbol, { ...point, name });
    } else {
      references.push({ symbol, point, role: symbolRoles & SymbolRole.Import ? 'import' : 'reference' });
    }
  }
}
const links = [];
for (const { symbol, point, role } of references) {
  const target = definitions.get(symbol);
  if (target && target.path !== point.path && /^[\w$]+$/.test(target.name || '')) {
    links.push({ source: point, target, role });
  }
}
console.log(JSON.stringify({ documents: index.documents.length, links }));
