/**
 * dbTypesMeta.tsx — Centralized icon/color/label metadata for each database type.
 *
 * Icons: Official brand logos via @iconify/react (logos + devicon icon sets).
 *   - PostgreSQL → actual elephant logo (logos:postgresql)
 *   - MySQL      → actual dolphin logo  (logos:mysql)
 *   - SQL Server → red mesh logo        (logos:microsoft-sql-server)
 *   - SQLite     → devicon SVG          (devicon:sqlite)
 *   - CSV/Excel/Parquet/JSON → devicon  (devicon:*)
 *
 * Used across ConnectionDialog, ConnectionList, SchemaExplorer, Database.tsx
 */

import React from 'react';
import { Icon } from '@iconify/react';
import type { SxProps, Theme } from '@mui/material';
import { Box } from '@mui/material';

export type DbTypeKey =
  | 'sqlite' | 'csv' | 'excel' | 'parquet' | 'json'
  | 'postgresql' | 'mysql' | 'mssql' | 'mongodb';

export interface DbTypeMeta {
  icon: React.FC<{ size?: number; sx?: SxProps<Theme> }>;
  label: string;
  color: string;
  ext: string;
  placeholder?: string;
  defaultHost?: string;
  defaultPort?: number;
}

// ─── Icon factory — wraps @iconify/react Icon in a consistent component API ──

function makeIcon(
  iconName: string,
  fallbackColor?: string,
): React.FC<{ size?: number; sx?: SxProps<Theme> }> {
  return function IconComponent({ size = 20, sx }) {
    return (
      <Box
        component="span"
        sx={{
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          lineHeight: 0,
          ...sx,
        }}
      >
        <Icon
          icon={iconName}
          width={size}
          height={size}
          color={fallbackColor}
        />
      </Box>
    );
  };
}

// ─── Official brand icon components ──────────────────────────────────────────

// Real PostgreSQL elephant (blue elephant head)
const PostgreSQLIcon = makeIcon('logos:postgresql');

// Real MySQL dolphin (blue/orange dolphin)
const MySQLIcon = makeIcon('logos:mysql');

// Real SQL Server red geometric mesh/diamond logo (devicon has the actual icon)
const MSSQLIcon = makeIcon('devicon:microsoftsqlserver');

// SQLite — devicon has the real logo
const SQLiteIcon = makeIcon('devicon:sqlite');

// CSV — no icon set has a CSV icon, so use a clean custom SVG
const CSVIcon: React.FC<{ size?: number; sx?: SxProps<Theme> }> = ({ size = 20, sx }) => (
  <Box
    component="span"
    sx={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', lineHeight: 0, ...sx }}
  >
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <rect width="24" height="24" rx="4" fill="#22863a"/>
      {/* grid lines */}
      <line x1="0" y1="8" x2="24" y2="8" stroke="white" strokeWidth="1.2" strokeOpacity="0.55"/>
      <line x1="0" y1="14" x2="24" y2="14" stroke="white" strokeWidth="1.2" strokeOpacity="0.55"/>
      <line x1="0" y1="20" x2="24" y2="20" stroke="white" strokeWidth="1.2" strokeOpacity="0.55"/>
      <line x1="8" y1="0" x2="8" y2="24" stroke="white" strokeWidth="1.2" strokeOpacity="0.55"/>
      <line x1="16" y1="0" x2="16" y2="24" stroke="white" strokeWidth="1.2" strokeOpacity="0.55"/>
      {/* CSV label */}
      <text x="12" y="6" textAnchor="middle" dominantBaseline="middle" fontSize="5.5" fill="white" fontWeight="800" fontFamily="system-ui, sans-serif" letterSpacing="0.3">CSV</text>
    </svg>
  </Box>
);

// Excel — Microsoft Excel green icon
const ExcelIcon = makeIcon('vscode-icons:file-type-excel');

// Apache Parquet — use the official color or a file icon
const ParquetIcon = makeIcon('vscode-icons:file-type-parquet');

// JSON — use the VS Code JSON icon
const JSONIcon = makeIcon('vscode-icons:file-type-json');

// MongoDB — real MongoDB leaf logo
const MongoDBIcon = makeIcon('logos:mongodb-icon');

// ─── Meta registry ────────────────────────────────────────────────────────────

export const DB_TYPE_META: Record<DbTypeKey, DbTypeMeta> = {
  sqlite: {
    icon: SQLiteIcon,
    label: 'SQLite',
    color: '#0F80CC',
    ext: '.db / .sqlite',
    placeholder: '/app/storage/metadata.db',
  },
  csv: {
    icon: CSVIcon,
    label: 'CSV',
    color: '#4CAF50',
    ext: '.csv / .tsv',
    placeholder: '/app/storage/data.csv',
  },
  excel: {
    icon: ExcelIcon,
    label: 'Excel',
    color: '#217346',
    ext: '.xlsx / .xls',
    placeholder: '/app/storage/report.xlsx',
  },
  parquet: {
    icon: ParquetIcon,
    label: 'Parquet',
    color: '#E65100',
    ext: '.parquet',
    placeholder: '/app/storage/data.parquet',
  },
  json: {
    icon: JSONIcon,
    label: 'JSON',
    color: '#F59E0B',
    ext: '.json',
    placeholder: '/app/storage/data.json',
  },
  postgresql: {
    icon: PostgreSQLIcon,
    label: 'PostgreSQL',
    color: '#336791',
    ext: 'Port 5432',
    defaultHost: 'localhost',
    defaultPort: 5432,
  },
  mysql: {
    icon: MySQLIcon,
    label: 'MySQL',
    color: '#00758F',
    ext: 'Port 3306',
    defaultHost: 'localhost',
    defaultPort: 3306,
  },
  mssql: {
    icon: MSSQLIcon,
    label: 'SQL Server',
    color: '#CC2927',
    ext: 'Port 1433',
    defaultHost: 'localhost',
    defaultPort: 1433,
  },
  mongodb: {
    icon: MongoDBIcon,
    label: 'MongoDB',
    color: '#47A248',
    ext: 'Port 27017',
    defaultHost: 'localhost',
    defaultPort: 27017,
  },
};

/** Get meta for a connector_type string (with fallback). */
export function getDbMeta(type: string): DbTypeMeta {
  return DB_TYPE_META[type as DbTypeKey] ?? {
    icon: SQLiteIcon,
    label: type,
    color: '#9E9E9E',
    ext: '',
  };
}
