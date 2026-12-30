export function modelLabel(name: string, factoryModel?: null | string) {
  const factory = factoryModel?.trim();
  return factory ? `${name}（${factory}）` : name;
}
