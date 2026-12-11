function normalize(text) {
  return text.normalize('NFKC').toLowerCase().replace(/[\p{P}\p{Z}\s]/gu, '');
}

const graphemes = new Intl.Segmenter('zh');
const sentences = new Intl.Segmenter('zh', { granularity: 'sentence' });

function indexParagraph(paragraph) {
  let key = '';
  const offsets = [];
  for (const { segment, index } of graphemes.segment(paragraph)) {
    const normalized = normalize(segment);
    key += normalized;
    for (let i = 0; i < normalized.length; i += 1) {
      offsets.push([index, index + segment.length]);
    }
  }
  return { key, offsets };
}

function findOccurrences(text, quote) {
  const ranges = [];
  for (let start = text.indexOf(quote); start !== -1; start = text.indexOf(quote, start + 1)) {
    ranges.push([start, start + quote.length]);
  }
  return ranges;
}

export function linkReviewParagraphs(paragraphs, findings) {
  const indexed = paragraphs.map(indexParagraph);
  const byFinding = new Map();
  const byParagraph = new Map();
  const quoteRangesByFinding = new Map();
  let length = 0;
  const indexRanges = indexed.map(({ key }) => {
    const start = length;
    length += key.length;
    return [start, length];
  });
  const joined = indexed.map(({ key }) => key).join('');

  findings.forEach((finding, index) => {
    const quote = finding?.quote;
    const text = typeof quote === 'string' ? quote.trim() : '';
    const { key } = indexParagraph(text);
    if (!key) return;
    const matched = new Map();
    paragraphs.forEach((paragraph, paragraphIndex) => {
      const entry = indexed[paragraphIndex];
      const exact = findOccurrences(paragraph, text);
      const ranges = exact.length || key.length < 2 ? exact
        : findOccurrences(entry.key, key).map(([start, end]) => [entry.offsets[start][0], entry.offsets[end - 1][1]]);
      if (ranges.length) matched.set(paragraphIndex, ranges);
    });
    if (!matched.size && key.length >= 2) {
      for (const [start, end] of findOccurrences(joined, key)) {
        indexRanges.forEach(([from, to], paragraphIndex) => {
          const localStart = Math.max(start, from) - from;
          const localEnd = Math.min(end, to) - from;
          if (localStart >= localEnd) return;
          const { offsets } = indexed[paragraphIndex];
          if (!matched.has(paragraphIndex)) matched.set(paragraphIndex, []);
          matched.get(paragraphIndex).push([offsets[localStart][0], offsets[localEnd - 1][1]]);
        });
      }
    }
    if (!matched.size) return;
    const findingId = `f-${index}`;
    byFinding.set(findingId, [...matched.keys()]);
    quoteRangesByFinding.set(findingId, matched);
    for (const paragraphIndex of matched.keys()) {
      if (!byParagraph.has(paragraphIndex)) byParagraph.set(paragraphIndex, []);
      byParagraph.get(paragraphIndex).push(findingId);
    }
  });
  return { byFinding, byParagraph, quoteRangesByFinding };
}

export function reviewSentenceParts(paragraph, quoteRanges) {
  if (!quoteRanges?.length) return null;
  return Array.from(sentences.segment(paragraph), ({ segment, index }) => ({
    text: segment,
    highlighted: quoteRanges.some(([start, end]) => start < index + segment.length && end > index),
  }));
}

export function revealReviewItem(container, item) {
  if (!container || !item) return;
  const view = container.getBoundingClientRect();
  const target = item.getBoundingClientRect();
  const offset = target.top - view.top - 8;
  if (offset < 0 || target.bottom > view.bottom - 8) {
    container.scrollBy({ top: offset, behavior: 'smooth' });
  }
}
