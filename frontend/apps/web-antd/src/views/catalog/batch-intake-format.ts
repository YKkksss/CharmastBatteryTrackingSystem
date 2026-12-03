import type { BatchIntakeInput } from '#/api/core/batch-intake';

export const intakeRowLimit = 100;

const fields = [
  'model_key',
  'color_key',
  'manufacture_month',
  'batch_code',
  'usage_class',
  'owner_id',
] as const;

type PasteError = 'empty' | 'format' | 'limit';
type PasteResult = { error: PasteError } | { rows: BatchIntakeInput[] };

function readRecords(content: string, delimiter: string) {
  const records: string[][] = [];
  let record: string[] = [];
  let value = '';
  let quoted = false;
  let closed = false;

  function finishValue() {
    record.push(value);
    value = '';
    closed = false;
  }

  function finishRecord() {
    finishValue();
    records.push(record);
    record = [];
  }

  for (let index = 0; index < content.length; index++) {
    const symbol = content[index];
    if (quoted) {
      if (symbol !== '"') {
        value += symbol;
      } else if (content[index + 1] === '"') {
        value += symbol;
        index++;
      } else {
        quoted = false;
        closed = true;
      }
    } else if (symbol === delimiter) {
      finishValue();
    } else if (symbol === '\r' || symbol === '\n') {
      if (symbol === '\r' && content[index + 1] === '\n') index++;
      finishRecord();
    } else if (symbol === '"' && !value && !closed) {
      quoted = true;
    } else if (closed) {
      return undefined;
    } else {
      value += symbol;
    }
  }

  if (quoted) return undefined;
  if (record.length || value || closed) finishRecord();
  return records;
}

function fieldDelimiter(content: string) {
  let quoted = false;

  for (const symbol of content) {
    if (symbol === '"') quoted = !quoted;
    if (quoted) continue;
    if (symbol === ',' || symbol === '\t') return symbol;
    if (symbol === '\r' || symbol === '\n') break;
  }

  return ',';
}

export function parseBatchIntakePaste(input: string): PasteResult {
  if (!input.trim()) return { error: 'empty' };
  if (input.length > 200_000) return { error: 'limit' };

  const content = input.replace(/^\uFEFF/u, '');
  const records = readRecords(
    content,
    fieldDelimiter(content.replace(/^[\r\n]+/u, '')),
  );
  if (!records) return { error: 'format' };
  const values = records
    .map((record, index) => ({ record, row: index + 1 }))
    .filter(({ record }) => record.some(Boolean));
  if (!values.length) return { error: 'empty' };
  if (
    values[0]?.record.every((field, index) => field.trim() === fields[index])
  ) {
    values.shift();
  }
  if (!values.length) return { error: 'empty' };
  if (values.length > intakeRowLimit) return { error: 'limit' };
  if (values.some(({ record }) => record.length < 5 || record.length > 6)) {
    return { error: 'format' };
  }

  return {
    rows: values.map(
      ({
        record: [
          model_key,
          color_key,
          manufacture_month,
          batch_code,
          usage_class,
          owner_id,
        ],
        row,
      }) => ({
        batch_code: batch_code ?? '',
        color_key: color_key ?? '',
        manufacture_month: manufacture_month ?? '',
        model_key: model_key ?? '',
        owner_id: owner_id || undefined,
        row_no: row,
        usage_class: usage_class ?? '',
      }),
    ),
  };
}

function safeCsvField(value: string) {
  const safe = /^[\t\r\n]|^\s*[=+@\-＝＋＠－]/u.test(value)
    ? `'${value}`
    : value;
  return `"${safe.replaceAll('"', '""')}"`;
}

export function saveCsv(filename: string, file: Blob | string[][]) {
  const blob = Array.isArray(file)
    ? new Blob(
        [
          '\uFEFF',
          file.map((line) => line.map(safeCsvField).join(',')).join('\r\n'),
        ],
        {
          type: 'text/csv;charset=utf-8',
        },
      )
    : file;
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
