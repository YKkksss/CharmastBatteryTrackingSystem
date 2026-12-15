export interface ScanLayoutItem {
  key: string;
  label: string;
}

export function orderedLayoutItems<T extends ScanLayoutItem>(
  items: T[],
  order: string[] = [],
) {
  const entries = new Map(items.map((item) => [item.key, item]));
  const keys = new Set([...order, ...entries.keys()]);
  return Array.from(keys).flatMap((key) => {
    const entry = entries.get(key);
    return entry ? [entry] : [];
  });
}

export function moveLayoutItem(
  order: string[],
  displayed: ScanLayoutItem[],
  index: number,
  offset: number,
) {
  const current = displayed[index];
  const neighbor = displayed[index + offset];
  if (!current || !neighbor) return order;
  const result = [...new Set([...order, ...displayed.map((item) => item.key)])];
  const from = result.indexOf(current.key);
  const to = result.indexOf(neighbor.key);
  result[from] = neighbor.key;
  result[to] = current.key;
  return result;
}

export function changeHiddenItems(
  items: string[] | undefined,
  key: string,
  visible: boolean,
) {
  const hidden = new Set(items);
  if (visible) hidden.delete(key);
  else hidden.add(key);
  return [...hidden];
}
