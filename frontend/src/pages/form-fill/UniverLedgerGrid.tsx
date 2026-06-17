import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef } from 'react';
import {
  createUniver, LocaleType, mergeLocales,
  type ICellData, type CellValue, type IWorkbookData, type IRange,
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
// The component reads `columns`/`initialRows`/`headerGroups` ONCE at mount. When
// the selected form changes, the parent must remount it with a fresh `key` (e.g.
// the form id) so the workbook is rebuilt for the new schema.
// ---------------------------------------------------------------------------

export interface LedgerColumn {
  field_name: string;
  field_alias?: string;
  required?: boolean;
  type?: string;
  /** P-B2: per-column 口径/说明 shown to the filler (rendered as a legend by the parent). */
  remark?: string;
}

/** P-C2 ④: a grouped/merged header band. Groups cover columns left-to-right;
 *  `span` columns get a merged parent label above their individual titles. An
 *  empty `label` represents an ungrouped run (those columns get a normal title). */
export interface HeaderGroup {
  label: string;
  span: number;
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
  /** Optional grouped header bands (merged parent labels above column titles). */
  headerGroups?: HeaderGroup[];
  lang?: 'zh' | 'en';
  height?: number;
  /** Blank rows appended below the data for pasting/adding more. 0 = exact fit (read-only view). */
  extraRows?: number;
  /** When true the workbook is locked (no edit/paste/delete) — e.g. a submitted batch. */
  readOnly?: boolean;
  /** Strip the spreadsheet chrome (toolbar/formula bar/footer tabs) for a clean
   *  read-only record view — just the grid cells. */
  bare?: boolean;
  /** Fired (debounced by Univer's own batching) whenever a cell value changes. */
  onDirty?: () => void;
}

const HEADER_BG = '#fafafa';
const INVALID_BG = '#ffccc7';
const CLEAR_BG = '#ffffff';
const PASTE_HEADROOM = 200;
// Univer cell-style alignment enums: horizontal 2 = center, vertical 2 = middle.
const HEADER_STYLE = { bl: 1, bg: { rgb: HEADER_BG }, ht: 2, vt: 2 } as const;

let _uidSeq = 0;
const newUid = () => `r${Date.now().toString(36)}_${_uidSeq++}`;

const UniverLedgerGrid = forwardRef<UniverLedgerGridHandle, Props>(function UniverLedgerGrid(
  { columns, initialRows = [], headerGroups, lang = 'zh', height = 460, extraRows = PASTE_HEADROOM, readOnly = false, bare = false, onDirty }, ref,
) {
  const containerRef = useRef<HTMLDivElement>(null);
  const apiRef = useRef<ReturnType<typeof createUniver>['univerAPI'] | null>(null);
  // Stable row_uid per data-row index. Seeded from initialRows; grown lazily for
  // pasted/added rows on read-out so each emitted row keeps a consistent uid.
  const rowUidsRef = useRef<string[]>(initialRows.map(r => r._key));
  const colCount = Math.max(columns.length, 1);

  // Expand header groups into a per-column parent label (null = ungrouped). Groups
  // consume columns left-to-right; if they don't cover everything, the rest stay null.
  const groupLabelOf = useMemo(() => {
    const out: (string | null)[] = new Array(colCount).fill(null);
    let j = 0;
    for (const g of headerGroups || []) {
      const end = Math.min(j + Math.max(0, g.span || 0), colCount);
      for (let k = j; k < end; k++) out[k] = g.label || null;
      j = end;
      if (j >= colCount) break;
    }
    return out;
    // headerGroups/columns are mount-fixed (parent remounts via key on schema change)
  }, [colCount, headerGroups]);
  const headerRows = groupLabelOf.some(l => l !== null) ? 2 : 1;

  useEffect(() => {
    if (!containerRef.current) return;

    const cellData: Record<number, Record<number, ICellData>> = {};
    const mergeData: IRange[] = [];
    const titleRow = headerRows - 1; // 0 when single-row, 1 when grouped

    // header: column titles on the title row
    cellData[titleRow] = {};
    columns.forEach((c, j) => {
      cellData[titleRow][j] = { v: (c.field_alias || c.field_name) as CellValue, s: { ...HEADER_STYLE } };
    });

    if (headerRows === 2) {
      cellData[0] = cellData[0] || {};
      // horizontal merges for consecutive same-label grouped columns
      let j = 0;
      while (j < colCount) {
        const label = groupLabelOf[j];
        if (label === null) {
          // ungrouped column: title spans both header rows (vertical merge)
          cellData[0][j] = { v: (columns[j]?.field_alias || columns[j]?.field_name || '') as CellValue, s: { ...HEADER_STYLE } };
          delete cellData[titleRow][j]; // value lives in the merged top cell
          mergeData.push({ startRow: 0, startColumn: j, endRow: 1, endColumn: j });
          j += 1;
        } else {
          let end = j;
          while (end + 1 < colCount && groupLabelOf[end + 1] === label) end += 1;
          cellData[0][j] = { v: label as CellValue, s: { ...HEADER_STYLE } };
          if (end > j) mergeData.push({ startRow: 0, startColumn: j, endRow: 0, endColumn: end });
          j = end + 1;
        }
      }
    }

    // data rows below the header band
    initialRows.forEach((r, i) => {
      const rd: Record<number, ICellData> = {};
      columns.forEach((c, j) => {
        const v = r[c.field_name];
        if (v != null && v !== '') rd[j] = { v: String(v) as CellValue };
      });
      cellData[i + headerRows] = rd;
    });

    const rowCount = headerRows + initialRows.length + extraRows;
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
          // Keep the whole header band visible while scrolling the body.
          freeze: { startRow: headerRows, startColumn: 0, ySplit: headerRows, xSplit: 0 },
          cellData,
          mergeData,
        },
      },
    };

    const { univerAPI } = createUniver({
      locale: lang === 'en' ? LocaleType.EN_US : LocaleType.ZH_CN,
      locales: {
        [LocaleType.EN_US]: mergeLocales(UniverPresetSheetsCoreEnUS),
        [LocaleType.ZH_CN]: mergeLocales(UniverPresetSheetsCoreZhCN),
      },
      presets: [UniverSheetsCorePreset({
        container: containerRef.current,
        ...(bare ? { header: false, footer: false, formulaBar: false, contextMenu: false } : {}),
      })],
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

  // Lock/unlock the live workbook when readOnly flips (e.g. draft -> submitted)
  // without remounting, so the submitted content stays visible but un-editable.
  useEffect(() => {
    apiRef.current?.getActiveWorkbook()?.setEditable(!readOnly);
  }, [readOnly]);

  useImperativeHandle(ref, (): UniverLedgerGridHandle => ({
    getRows: () => {
      const sheet = apiRef.current?.getActiveWorkbook()?.getActiveSheet();
      if (!sheet) return [];
      const lastRow = sheet.getLastRow(); // 0-based index of last row with content
      if (lastRow < headerRows) return [];
      const values = sheet.getRange(headerRows, 0, lastRow - headerRows + 1, colCount).getValues();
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
      if (lastRow < headerRows) return;
      // Reset the data area, then repaint only the offending cells.
      sheet.getRange(headerRows, 0, lastRow - headerRows + 1, colCount).setBackground(CLEAR_BG);
      const colByField = new Map(columns.map((c, j) => [c.field_name, j]));
      const rowByUid = new Map(rowUidsRef.current.map((uid, i) => [uid, i]));
      invalid.forEach(({ rowUid, fields }) => {
        const i = rowByUid.get(rowUid);
        if (i == null) return;
        const cols = fields.map(f => colByField.get(f)).filter((j): j is number => j != null);
        if (cols.length) {
          cols.forEach(j => sheet.getRange(i + headerRows, j, 1, 1).setBackground(INVALID_BG));
        } else {
          // row invalid but no cell pinpointed -> highlight the whole row
          sheet.getRange(i + headerRows, 0, 1, colCount).setBackground(INVALID_BG);
        }
      });
    },
    clearInvalid: () => {
      const sheet = apiRef.current?.getActiveWorkbook()?.getActiveSheet();
      if (!sheet) return;
      const lastRow = sheet.getLastRow();
      if (lastRow < headerRows) return;
      sheet.getRange(headerRows, 0, lastRow - headerRows + 1, colCount).setBackground(CLEAR_BG);
    },
  }), [columns, colCount, headerRows]);

  return <div ref={containerRef} style={{ width: '100%', height, border: '1px solid #f0f0f0' }} />;
});

export default UniverLedgerGrid;
