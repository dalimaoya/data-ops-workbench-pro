import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react';
import {
  createUniver, LocaleType, mergeLocales,
  type ICellData, type CellValue, type IWorkbookData,
} from '@univerjs/presets';
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core';
import UniverPresetSheetsCoreEnUS from '@univerjs/preset-sheets-core/locales/en-US';
import UniverPresetSheetsCoreZhCN from '@univerjs/preset-sheets-core/locales/zh-CN';
import '@univerjs/preset-sheets-core/lib/index.css';

// ---------------------------------------------------------------------------
// Univer-backed "ledger" grid for multi-row batch filling. Replaces the AntD
// editable table: paste a block straight from Excel, edit cell-by-cell, and
// highlight cells the backend flagged invalid. The Univer workbook is the
// source of truth for cell values; the parent pulls rows out via the ref at
// save/validate time (getRows), mirroring the previous pull-based toPayload().
//
// The component reads `columns`/`initialRows` ONCE at mount. When the selected
// form changes, the parent must remount it with a fresh `key` (e.g. the form id)
// so the workbook is rebuilt for the new schema.
// ---------------------------------------------------------------------------

export interface LedgerColumn {
  field_name: string;
  field_alias?: string;
  required?: boolean;
  type?: string;
}

export interface LedgerRow {
  _key: string;
  [field: string]: unknown;
}

/** One invalid row from the validate report: the offending field_names (grid
 *  column keys). An empty `fields` list means the row is invalid but no specific
 *  cell was pinpointed (e.g. a cross-field rule) -> the whole row is highlighted. */
export interface InvalidRow {
  rowUid: string;
  fields: string[];
}

export interface UniverLedgerGridHandle {
  /** Read the current non-empty data rows out of the sheet (pull at save time). */
  getRows: () => LedgerRow[];
  /** Paint a red background on the invalid cells (or whole row when unpinpointed). */
  setInvalid: (invalid: InvalidRow[]) => void;
  /** Clear any invalid highlighting. */
  clearInvalid: () => void;
}

interface Props {
  columns: LedgerColumn[];
  initialRows?: LedgerRow[];
  lang?: 'zh' | 'en';
  height?: number;
  /** Fired (debounced by Univer's own batching) whenever a cell value changes. */
  onDirty?: () => void;
}

const HEADER_BG = '#fafafa';
const INVALID_BG = '#ffccc7';
const CLEAR_BG = '#ffffff';
const PASTE_HEADROOM = 200;

let _uidSeq = 0;
const newUid = () => `r${Date.now().toString(36)}_${_uidSeq++}`;

const UniverLedgerGrid = forwardRef<UniverLedgerGridHandle, Props>(function UniverLedgerGrid(
  { columns, initialRows = [], lang = 'zh', height = 460, onDirty }, ref,
) {
  const containerRef = useRef<HTMLDivElement>(null);
  const apiRef = useRef<ReturnType<typeof createUniver>['univerAPI'] | null>(null);
  // Stable row_uid per data-row index. Seeded from initialRows; grown lazily for
  // pasted/added rows on read-out so each emitted row keeps a consistent uid.
  const rowUidsRef = useRef<string[]>(initialRows.map(r => r._key));
  const colCount = Math.max(columns.length, 1);

  useEffect(() => {
    if (!containerRef.current) return;

    // Build the initial workbook: header row 0 (field aliases), data rows below.
    const cellData: Record<number, Record<number, ICellData>> = { 0: {} };
    columns.forEach((c, j) => {
      cellData[0][j] = { v: (c.field_alias || c.field_name) as CellValue, s: { bl: 1, bg: { rgb: HEADER_BG } } };
    });
    initialRows.forEach((r, i) => {
      const rd: Record<number, ICellData> = {};
      columns.forEach((c, j) => {
        const v = r[c.field_name];
        if (v != null && v !== '') rd[j] = { v: String(v) as CellValue };
      });
      cellData[i + 1] = rd;
    });

    const rowCount = initialRows.length + PASTE_HEADROOM;
    const data: Partial<IWorkbookData> = {
      id: 'ledger',
      name: 'Ledger',
      sheetOrder: ['data'],
      sheets: {
        data: {
          id: 'data',
          name: 'Ledger',
          rowCount,
          columnCount: colCount,
          // Keep the header visible while scrolling the body.
          freeze: { startRow: 1, startColumn: 0, ySplit: 1, xSplit: 0 },
          cellData,
        },
      },
    };

    const { univerAPI } = createUniver({
      locale: lang === 'en' ? LocaleType.EN_US : LocaleType.ZH_CN,
      locales: {
        [LocaleType.EN_US]: mergeLocales(UniverPresetSheetsCoreEnUS),
        [LocaleType.ZH_CN]: mergeLocales(UniverPresetSheetsCoreZhCN),
      },
      presets: [UniverSheetsCorePreset({ container: containerRef.current })],
    });
    apiRef.current = univerAPI;
    univerAPI.createWorkbook(data);

    const disposable = onDirty
      ? univerAPI.addEvent(univerAPI.Event.SheetValueChanged, () => onDirty())
      : null;

    return () => {
      disposable?.dispose();
      univerAPI.dispose();
      apiRef.current = null;
    };
    // Mount once for this form. Parent remounts (via key) when the schema changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useImperativeHandle(ref, (): UniverLedgerGridHandle => ({
    getRows: () => {
      const sheet = apiRef.current?.getActiveWorkbook()?.getActiveSheet();
      if (!sheet) return [];
      const lastRow = sheet.getLastRow(); // 0-based; 0 = header only
      if (lastRow < 1) return [];
      const values = sheet.getRange(1, 0, lastRow, colCount).getValues();
      const out: LedgerRow[] = [];
      values.forEach((rowVals, i) => {
        const hasValue = rowVals.some(v => v != null && String(v).trim() !== '');
        if (!hasValue) return;
        const uid = rowUidsRef.current[i] || (rowUidsRef.current[i] = newUid());
        const row: LedgerRow = { _key: uid };
        columns.forEach((c, j) => {
          const v = rowVals[j];
          row[c.field_name] = v == null ? '' : v;
        });
        out.push(row);
      });
      return out;
    },
    setInvalid: (invalid: InvalidRow[]) => {
      const sheet = apiRef.current?.getActiveWorkbook()?.getActiveSheet();
      if (!sheet) return;
      const lastRow = sheet.getLastRow();
      if (lastRow < 1) return;
      // Reset the data area, then repaint only the offending cells.
      sheet.getRange(1, 0, lastRow, colCount).setBackground(CLEAR_BG);
      const colByField = new Map(columns.map((c, j) => [c.field_name, j]));
      const rowByUid = new Map(rowUidsRef.current.map((uid, i) => [uid, i]));
      invalid.forEach(({ rowUid, fields }) => {
        const i = rowByUid.get(rowUid);
        if (i == null) return;
        const cols = fields.map(f => colByField.get(f)).filter((j): j is number => j != null);
        if (cols.length) {
          cols.forEach(j => sheet.getRange(i + 1, j, 1, 1).setBackground(INVALID_BG));
        } else {
          // row invalid but no cell pinpointed -> highlight the whole row
          sheet.getRange(i + 1, 0, 1, colCount).setBackground(INVALID_BG);
        }
      });
    },
    clearInvalid: () => {
      const sheet = apiRef.current?.getActiveWorkbook()?.getActiveSheet();
      if (!sheet) return;
      const lastRow = sheet.getLastRow();
      if (lastRow < 1) return;
      sheet.getRange(1, 0, lastRow, colCount).setBackground(CLEAR_BG);
    },
  }), [columns, colCount]);

  return <div ref={containerRef} style={{ width: '100%', height, border: '1px solid #f0f0f0' }} />;
});

export default UniverLedgerGrid;
