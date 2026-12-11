export function coverTextLines(text, style, direction, subtitle = false) {
  const lines = String(text || '').trim().split(/\r\n|[\n\r]/).map((line) => line.trim()).filter(Boolean);
  const maxLines = style?.title_max_lines || 2;
  const wrap = style?.title_wrap || 'legacy';
  if (lines.length !== 1 || direction === 'vertical' || wrap === 'preserve' ||
    (wrap === 'legacy' && (subtitle || style?.key === 'monochrome_gold'))) {
    return lines;
  }
  const threshold = subtitle ? 18 : 9;
  let chars = Array.from(lines[0]);
  let count = Math.min(maxLines, Math.ceil(chars.length / threshold));
  const result = [];
  while (count > 1) {
    const midpoint = Math.floor(chars.length / count);
    let cut = midpoint;
    let distance = Infinity;
    chars.forEach((character, index) => {
      if (index >= 2 && index < chars.length - 2 && '，、：？。；：！ ,!?:—|'.includes(character)) {
        const candidate = Math.abs(index + 1 - midpoint);
        if (candidate < distance && candidate <= Math.max(2, Math.floor(midpoint / 2))) {
          cut = index + 1;
          distance = candidate;
        }
      }
    });
    result.push(chars.slice(0, cut).join('').trim());
    chars = Array.from(chars.slice(cut).join('').trim());
    count -= 1;
  }
  return [...result, chars.join('')];
}
