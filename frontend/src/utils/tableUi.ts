import type { ReactNode } from 'react';
import type { TablePaginationConfig } from 'antd/es/table';
import { formatBeijingTime } from './formatTime';

export const DEFAULT_PAGE_SIZE_OPTIONS = ['20', '50', '100'];
export const DENSE_PAGE_SIZE_OPTIONS = ['10', '20', '50', '100'];
export const DETAIL_PAGE_SIZE_OPTIONS = ['50', '100', '200'];

export const ACTION_COLUMN_WIDTH = 120;
export const WIDE_ACTION_COLUMN_WIDTH = 160;
export const MULTI_ACTION_COLUMN_WIDTH = 240;
export const EXTRA_WIDE_ACTION_COLUMN_WIDTH = 280;
export const TIME_COLUMN_WIDTH = 180;
export const DEFAULT_EMPTY_TEXT = '暂无数据';

interface StandardPaginationOptions {
  current?: number;
  defaultPageSize?: number;
  pageSize?: number;
  total?: number;
  pageSizeOptions?: string[];
  showSizeChanger?: boolean;
  showTotal?: (total: number) => ReactNode;
  onChange?: (page: number, pageSize: number) => void;
}

export function createStandardPagination({
  current,
  defaultPageSize,
  pageSize,
  total,
  pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
  showSizeChanger = true,
  showTotal,
  onChange,
}: StandardPaginationOptions): TablePaginationConfig {
  return {
    current,
    defaultPageSize,
    pageSize,
    total,
    showSizeChanger,
    pageSizeOptions,
    showTotal,
    onChange,
  };
}

export function createTableLocale(emptyText: ReactNode = DEFAULT_EMPTY_TEXT) {
  return { emptyText };
}

export function renderTableTime(value: string | number | Date | null | undefined) {
  return formatBeijingTime(value);
}

export function tableScroll(x: number | string = 'max-content', y?: number | string) {
  return y === undefined ? { x } : { x, y };
}
