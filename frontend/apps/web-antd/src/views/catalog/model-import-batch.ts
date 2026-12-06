import type {
  ModelImportInput,
  ModelImportIssue,
  ModelImportPreview,
  ModelImportPreviewRow,
} from '#/api/core/model-import';

export interface ImportProblem {
  filename: string;
  reason: string;
  sheet?: string;
}

export function reviewImportRow(row: ModelImportPreviewRow) {
  const matches = new Map(
    row.color_matches?.map(({ name, variant_id }) => [name, variant_id]),
  );
  const colors = row.color_names.map((name) => ({
    name,
    reused: matches.has(name) ? Boolean(matches.get(name)) : undefined,
  }));
  const invalid = new Set(row.errors.map((error) => /^C\d+/u.exec(error)?.[0]));
  const fields = row.review_fields?.map((field) => ({
    ...field,
    invalid: invalid.has(field.cell),
  }));
  return { colors, fields };
}

export function collectProblems(
  files: ModelImportPreview['files'],
  rows: ModelImportIssue[],
) {
  const problems: ImportProblem[] = [];
  for (const { filename, error } of files) {
    if (error) problems.push({ filename, reason: error });
  }
  for (const { filename, sheet, errors } of rows) {
    for (const reason of errors) problems.push({ filename, sheet, reason });
  }
  return problems;
}

export function prepareImport(
  preview: ModelImportPreview,
  selectedBrand?: string,
) {
  const problems = collectProblems(preview.files, preview.items);
  const brand = selectedBrand || preview.brand_id;
  if (!brand || problems.length || !preview.items.length) return { problems };
  const items: ModelImportInput[] = preview.items.map((row) => ({
    filename: row.filename,
    sheet: row.sheet,
    row: row.row,
    brand_hint: row.brand_hint,
    factory_model: row.factory_model?.trim() ?? '',
    brand_model: row.brand_model.trim(),
    batch_number: row.batch_number,
    manufacture_month: row.manufacture_month,
    color_names: row.color_names,
    color_matches: row.color_matches,
    existing_model_id: row.existing_model_id,
    locale: row.locale,
    basic_info: row.basic_info,
    content: row.content,
    template_revision_id: row.template_revision_id,
  }));
  return { batch: { brand, items }, problems };
}

export function fileIssue(file: File, files: File[]) {
  if (!file.name.toLowerCase().endsWith('.xlsx')) return 'wrongFormat';
  if (!file.size) return 'emptyFile';
  if (file.size > 10 * 1024 * 1024) return 'tooLarge';
  if (files.length >= 20) return 'tooMany';
  if (files.some((item) => item.name.toLowerCase() === file.name.toLowerCase()))
    return 'duplicateFile';
  if (
    files.reduce((sum, item) => sum + item.size, file.size) >
    40 * 1024 * 1024
  )
    return 'tooLargeTotal';
}
